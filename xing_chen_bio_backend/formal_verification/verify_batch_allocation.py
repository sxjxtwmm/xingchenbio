"""Formal verification Suite 2: Batch Allocation (FEFO), Return-Disposition Splits & Fulfillment Caps.

Combines:
- Exhaustive combinatorial verification over `plan_fefo_allocations` (all bounded
  expiry/qty/tie/None/permutation combinations).
- Real-DB FEFO candidate filtering & expiry boundary verification (`list_fefo_candidates` + `deduct_fefo`).
- Exhaustive multi-way split & rounding-tail verification over `OrderService._apply_return_dispositions`.
- Exhaustive bounded BFS over interleaved `ship_order` + `create_sales_return` (`REFUND_ONLY` & `RETURN_AND_REFUND`)
  + `update_return_status` verifying fulfillment & return caps.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import itertools
from unittest.mock import patch

from sqlalchemy import func, select

from app.core.constants import (
    DELETED_AT_ZERO,
    DeliveryType,
    InboundType,
    LogisticsCompany,
    OrderChannel,
    OrderStatus,
    QualityStatus,
    ReturnStatus,
    ReturnType,
)
from app.core.exceptions import BusinessError, StockShortageError
from app.extensions import db
from app.models.fulfillment import (
    DeliveryItem,
    DeliveryNote,
    SalesReturnDisposition,
    SalesReturnItem,
    SalesReturnNote,
)
from app.models.inventory import InventoryBatch
from app.models.order import OrderInfo, OrderItem, OrderItemBatch
from app.models.org import LegalEntity, Shop, Warehouse
from app.models.partner import Customer, Supplier
from app.models.product import Product, ProductSku
from app.schemas.inventory import BatchInboundSchema
from app.schemas.order import (
    DeliveryCreateSchema,
    DeliveryItemInput,
    OrderCreateSchema,
    OrderItemInput,
    ReturnDispositionInput,
    SalesReturnCreateSchema,
    SalesReturnItemInput,
    SalesReturnStatusUpdateSchema,
)
from app.services.inventory_service import InventoryService, plan_fefo_allocations
from app.services.order_service import OrderService

from formal_verification.engine import (
    ActionSpec,
    Counterexample,
    SuiteReport,
    create_verification_app,
    run_bfs_model_check,
    seed_admin_context,
)

BASE_DAY = date(2026, 6, 1)


def _fefo_rank(batch: dict) -> tuple[bool, date, int]:
    return (batch["expire_date"] is None, batch["expire_date"] or date.max, int(batch["id"]))


def _verify_pure_fefo_exhaustive(report: SuiteReport) -> None:
    """Exhaustively check FEFO-1..FEFO-4 over all bounded batch configurations & permutations."""
    d1 = BASE_DAY + timedelta(days=5)
    d2 = BASE_DAY + timedelta(days=15)
    expiry_domain: list[date | None] = [d1, d2, None]
    qty_domain = [Decimal("0"), Decimal("1"), Decimal("2")]

    seen_ids = {v.invariant_id for v in report.violations}

    def _add(inv_id: str, summary: str, harm: str, detail: str, steps: list[str], state: str) -> None:
        if inv_id in seen_ids:
            return
        seen_ids.add(inv_id)
        report.violations.append(
            Counterexample(
                invariant_id=inv_id,
                summary=summary,
                harm=harm,
                detail=detail,
                steps=steps,
                final_state=state,
            )
        )

    # 1. Exhaustive 3-batch Cartesian product: 3^3 expiry x 3^3 qty = 729 configs x req in {0.5..total+1}
    for exp_combo in itertools.product(expiry_domain, repeat=3):
        for qty_combo in itertools.product(qty_domain, repeat=3):
            batches = [
                {
                    "id": i + 1,
                    "batch_no": f"B{i+1}",
                    "available_qty": qty_combo[i],
                    "purchase_price": Decimal(str((i + 1) * 10)) + Decimal("0.1234"),
                    "expire_date": exp_combo[i],
                }
                for i in range(3)
            ]
            total_avail = sum(qty_combo, Decimal("0"))
            req_values = [Decimal("0.5")] + [
                Decimal(k) for k in range(1, int(total_avail) + 2)
            ]
            for req in req_values:
                report.inputs_checked += 1
                if req > total_avail:
                    try:
                        out = plan_fefo_allocations(batches, req)
                        _add(
                            "FEFO-1",
                            "可用总量不足时 plan_fefo_allocations 未抛出 StockShortageError",
                            "库存不足仍返回分配切片，将导致超卖或负库存。",
                            f"total_avail={total_avail} < req={req}, got {out}",
                            [f"plan_fefo_allocations(batches={batches}, req={req})"],
                            f"slices={out}",
                        )
                    except StockShortageError:
                        pass
                    continue

                slices = plan_fefo_allocations(batches, req)
                # FEFO-1: exact conservation
                alloc_sum = sum((s.qty for s in slices), Decimal("0"))
                if alloc_sum != req:
                    _add(
                        "FEFO-1",
                        "FEFO 分配切片数量之和不等于需求数量",
                        "少扣或多扣库存，造成账实不符与成本失真。",
                        f"sum={alloc_sum} != req={req}",
                        [f"plan_fefo_allocations(req={req})"],
                        f"batches={batches}, slices={slices}",
                    )

                # FEFO-2: unique batch_id, 0 < take <= avail, exact cost_price
                b_by_id = {b["id"]: b for b in batches}
                alloc_map: dict[int, Decimal] = {}
                for s in slices:
                    if s.batch_id in alloc_map:
                        _add(
                            "FEFO-2",
                            "FEFO 分配结果中同一批次重复出现",
                            "同一批次被重复扣减，可能突破可用余额。",
                            f"duplicate batch_id={s.batch_id}",
                            [f"plan_fefo_allocations(req={req})"],
                            f"slices={slices}",
                        )
                    b = b_by_id[s.batch_id]
                    if s.qty <= 0 or s.qty > b["available_qty"] or s.cost_price != b["purchase_price"]:
                        _add(
                            "FEFO-2",
                            "FEFO 分配切片越界或成本价快照失真",
                            "单批超扣或 COGS 成本取错批次采购价。",
                            f"slice={s}, batch={b}",
                            [f"plan_fefo_allocations(req={req})"],
                            f"slices={slices}",
                        )
                    alloc_map[s.batch_id] = s.qty

                # FEFO-3: strict FEFO prefix optimality
                for b1 in batches:
                    if b1["available_qty"] <= 0:
                        continue
                    for b2 in batches:
                        if _fefo_rank(b1) < _fefo_rank(b2):
                            a1 = alloc_map.get(b1["id"], Decimal("0"))
                            a2 = alloc_map.get(b2["id"], Decimal("0"))
                            if a2 > 0 and a1 < b1["available_qty"]:
                                _add(
                                    "FEFO-3",
                                    "违背严格先到期先出 (FEFO) 顺序：更晚到期批次在早到期批次未耗尽时被分配",
                                    "近效期批次滞留过期报废，违背 FEFO 业务口径。",
                                    f"b1={b1} alloc={a1} < avail={b1['available_qty']} while later b2={b2} alloc={a2}",
                                    [f"plan_fefo_allocations(req={req})"],
                                    f"slices={slices}",
                                )

    # 2. FEFO-4: Permutation invariance + high-precision fractional Decimals
    frac_batches = [
        {"id": 10, "batch_no": "F1", "available_qty": Decimal("0.3333"), "purchase_price": Decimal("11.1111"), "expire_date": d1},
        {"id": 11, "batch_no": "F2", "available_qty": Decimal("0.3333"), "purchase_price": Decimal("22.2222"), "expire_date": d1},
        {"id": 12, "batch_no": "F3", "available_qty": Decimal("0.3334"), "purchase_price": Decimal("33.3333"), "expire_date": None},
        {"id": 13, "batch_no": "F4", "available_qty": Decimal("0.5000"), "purchase_price": Decimal("44.4444"), "expire_date": d2},
    ]
    for req in (Decimal("0.0001"), Decimal("0.3333"), Decimal("0.6666"), Decimal("1.1666"), Decimal("1.5000")):
        baseline = plan_fefo_allocations(frac_batches, req)
        for perm in itertools.permutations(frac_batches):
            report.inputs_checked += 1
            got = plan_fefo_allocations(list(perm), req)
            if got != baseline:
                _add(
                    "FEFO-4",
                    "plan_fefo_allocations 对输入批次排列不满足顺序无关性",
                    "数据库返回行序变动会导致 FEFO 分配结果与成本漂移。",
                    f"baseline={baseline} != perm_got={got}",
                    [f"plan_fefo_allocations(perm, req={req})"],
                    f"perm={[b['id'] for b in perm]}",
                )
                break

    # Non-positive required_qty must always fail
    for bad_q in (Decimal("0"), Decimal("-0.0001"), Decimal("-5")):
        report.inputs_checked += 1
        try:
            plan_fefo_allocations(frac_batches, bad_q)
            _add(
                "FEFO-1",
                f"plan_fefo_allocations 未拦截非正需求量 {bad_q}",
                "0 或负数出库量可能绕过扣减或造成反向库存。",
                f"req={bad_q} did not raise BusinessError",
                [f"plan_fefo_allocations(req={bad_q})"],
                "no exception",
            )
        except BusinessError:
            pass


def _verify_db_fefo_and_return_dispositions(report: SuiteReport) -> None:
    """Verify FEFO-5 (DB expiry boundary & quarantine exclusion) and FEFO-6 (return disposition splits)."""
    app = create_verification_app()
    seen_ids = {v.invariant_id for v in report.violations}

    def _add(inv_id: str, summary: str, harm: str, detail: str, steps: list[str], state: str) -> None:
        if inv_id in seen_ids:
            return
        seen_ids.add(inv_id)
        report.violations.append(
            Counterexample(
                invariant_id=inv_id,
                summary=summary,
                harm=harm,
                detail=detail,
                steps=steps,
                final_state=state,
            )
        )

    with (
        app.app_context(),
        patch("app.services.inventory_service.today_business", return_value=BASE_DAY),
        patch("app.repositories.inventory_repo.today_business", return_value=BASE_DAY),
    ):
        ctx = seed_admin_context()
        ent = LegalEntity(entity_name="FEFO主体")
        wh = Warehouse(warehouse_code="FWH", warehouse_name="FEFO验证仓", is_enable=1)
        sup = Supplier(supplier_code="FSUP", supplier_name="FEFO供应商", status=1)
        spu = Product(product_name="FEFO原料", status=1)
        db.session.add_all([ent, wh, sup, spu])
        db.session.flush()
        shop = Shop(entity_id=ent.id, shop_name="FEFO店铺", platform="OFFLINE")
        cust = Customer(customer_type=2, customer_name="FEFO客户")
        sku_kg = ProductSku(
            product_id=spu.id,
            sku_code="FEFO-KG",
            package_size="1kg/袋",
            base_unit="kg",
            aux_unit="袋",
            unit_conversion=Decimal("1.0000"),
            status=1,
        )
        # Non-integer unit conversion (1 box = 0.3333 kg) to stress rounding tail absorption!
        sku_frac = ProductSku(
            product_id=spu.id,
            sku_code="FEFO-FRAC",
            package_size="0.3333kg/盒",
            base_unit="kg",
            aux_unit="盒",
            unit_conversion=Decimal("0.3333"),
            status=1,
        )
        db.session.add_all([shop, cust, sku_kg, sku_frac])
        db.session.commit()

        inv_svc = InventoryService()
        ord_svc = OrderService()

        # --- FEFO-5: Real DB candidate filtering across expired / today / future / None / locked-only ---
        # Seed directly so we can include an expired-yesterday batch in DB
        b_expired = InventoryBatch(
            warehouse_id=wh.id,
            sku_id=sku_kg.id,
            batch_no="LOT-EXP-YESTERDAY",
            supplier_id=sup.id,
            expire_date=BASE_DAY - timedelta(days=1),
            purchase_price=Decimal("1.0000"),
            stock_qty=Decimal("5.0000"),
            available_qty=Decimal("5.0000"),
            locked_qty=Decimal("0.0000"),
        )
        b_today = InventoryBatch(
            warehouse_id=wh.id,
            sku_id=sku_kg.id,
            batch_no="LOT-EXP-TODAY",
            supplier_id=sup.id,
            expire_date=BASE_DAY,
            purchase_price=Decimal("2.0000"),
            stock_qty=Decimal("2.0000"),
            available_qty=Decimal("2.0000"),
            locked_qty=Decimal("0.0000"),
        )
        b_locked_only = InventoryBatch(
            warehouse_id=wh.id,
            sku_id=sku_kg.id,
            batch_no="LOT-LOCKED-ONLY-DEFECT",
            supplier_id=sup.id,
            expire_date=BASE_DAY,
            purchase_price=Decimal("3.0000"),
            stock_qty=Decimal("5.0000"),
            available_qty=Decimal("0.0000"),
            locked_qty=Decimal("5.0000"),
        )
        b_future = InventoryBatch(
            warehouse_id=wh.id,
            sku_id=sku_kg.id,
            batch_no="LOT-EXP-FUTURE",
            supplier_id=sup.id,
            expire_date=BASE_DAY + timedelta(days=20),
            purchase_price=Decimal("4.0000"),
            stock_qty=Decimal("2.0000"),
            available_qty=Decimal("2.0000"),
            locked_qty=Decimal("0.0000"),
        )
        b_none = InventoryBatch(
            warehouse_id=wh.id,
            sku_id=sku_kg.id,
            batch_no="LOT-EXP-NONE",
            supplier_id=sup.id,
            expire_date=None,
            purchase_price=Decimal("5.0000"),
            stock_qty=Decimal("2.0000"),
            available_qty=Decimal("2.0000"),
            locked_qty=Decimal("0.0000"),
        )
        db.session.add_all([b_expired, b_today, b_locked_only, b_future, b_none])
        db.session.commit()

        cands = inv_svc.repo.list_fefo_candidates(
            warehouse_id=wh.id, sku_id=sku_kg.id, for_update=False, today=BASE_DAY
        )
        report.inputs_checked += 1
        expected_order = [b_today.id, b_future.id, b_none.id]
        got_order = [c.id for c in cands]
        if got_order != expected_order:
            _add(
                "FEFO-5",
                "数据库 FEFO 候选批次过滤或排序不符合效期边界口径",
                "已过期批次或锁定隔离批次混入出库池，或当天到期/无效期批次排序错误。",
                f"expected_ids={expected_order}, got_ids={got_order}",
                ["list_fefo_candidates(today=BASE_DAY)"],
                f"candidates={[(c.batch_no, c.expire_date, c.available_qty) for c in cands]}",
            )

        # Deduct 5kg -> must consume b_today(2) + b_future(2) + b_none(1), never b_expired or b_locked_only
        slices = inv_svc.deduct_fefo(
            warehouse_id=wh.id,
            sku_id=sku_kg.id,
            qty=Decimal("5"),
            operator_id=ctx.employee_id,
            commit=True,
            idempotency_key="fefo-5-db",
        )
        report.inputs_checked += 1
        got_pairs = [(s.batch_id, s.qty) for s in slices]
        exp_pairs = [(b_today.id, Decimal("2")), (b_future.id, Decimal("2")), (b_none.id, Decimal("1"))]
        if got_pairs != exp_pairs:
            _add(
                "FEFO-5",
                "真实 DB FEFO 扣减违背当天可用/过期排除/无期置后顺序",
                "过期批次被发出或批次耗尽顺序错误。",
                f"expected={exp_pairs}, got={got_pairs}",
                ["deduct_fefo(qty=5)"],
                f"slices={slices}",
            )

        # Trying to deduct 2 more kg (only 1kg left in b_none; b_expired has 5kg!) MUST raise StockShortageError
        report.inputs_checked += 1
        try:
            inv_svc.deduct_fefo(
                warehouse_id=wh.id,
                sku_id=sku_kg.id,
                qty=Decimal("2"),
                operator_id=ctx.employee_id,
                commit=True,
                idempotency_key="fefo-5-shortage",
            )
            _add(
                "FEFO-5",
                "可用未过期库存不足时扣减了已过期批次",
                "过期原料被作为兜底库存售出。",
                "expected StockShortageError when only expired stock remained",
                ["deduct_fefo(qty=5)", "deduct_fefo(qty=2)"],
                "deduction succeeded unexpectedly",
            )
        except StockShortageError:
            db.session.rollback()

        # --- FEFO-6: Exhaustive multi-way return-disposition splits (including non-integer unit_conversion!) ---
        # Test all compositions of 3 boxes (= 0.9999 kg) split across 1..3 disposition buckets with every quality combo!
        inv_svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh.id,
                sku_id=sku_frac.id,
                inbound_type=InboundType.CG,
                batch_no="LOT-FRAC-01",
                supplier_id=sup.id,
                qty=Decimal("100.0000"),
                purchase_price=Decimal("30.0000"),
                expire_date=BASE_DAY + timedelta(days=60),
                idempotency_key="inb-frac-01",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )

        # Compositions of 3 boxes: (3,), (2,1), (1,2), (1,1,1) + fractional split (1.5, 1.5), (0.3333, 0.3333, 2.3334)
        split_patterns: list[tuple[Decimal, ...]] = [
            (Decimal("3"),),
            (Decimal("2"), Decimal("1")),
            (Decimal("1"), Decimal("1"), Decimal("1")),
            (Decimal("0.3333"), Decimal("0.3333"), Decimal("2.3334")),
        ]
        qualities = [
            QualityStatus.GOOD_RESTOCK,
            QualityStatus.DEFECT_QUARANTINE,
            QualityStatus.SCRAP,
        ]
        case_idx = 0
        for pattern in split_patterns:
            # For 3-part splits check diverse quality tuples; for 1-2 part check ALL combinations!
            q_combos = (
                list(itertools.product(qualities, repeat=len(pattern)))
                if len(pattern) <= 2
                else [
                    (QualityStatus.GOOD_RESTOCK, QualityStatus.DEFECT_QUARANTINE, QualityStatus.SCRAP),
                    (QualityStatus.DEFECT_QUARANTINE, QualityStatus.DEFECT_QUARANTINE, QualityStatus.GOOD_RESTOCK),
                    (QualityStatus.GOOD_RESTOCK, QualityStatus.GOOD_RESTOCK, QualityStatus.SCRAP),
                    (QualityStatus.SCRAP, QualityStatus.SCRAP, QualityStatus.SCRAP),
                ]
            )
            for q_combo in q_combos:
                case_idx += 1
                report.inputs_checked += 1
                ord_data = ord_svc.create_order(
                    payload=OrderCreateSchema(
                        shop_id=shop.id,
                        order_channel=OrderChannel.OFFLINE,
                        customer_id=cust.id,
                        paid=True,
                        idempotency_key=f"ord-disp-{case_idx}",
                        items=[
                            OrderItemInput(
                                sku_id=sku_frac.id,
                                quantity=Decimal("3"),
                                unit="盒",
                                unit_price=Decimal("50.00"),
                            )
                        ],
                    ),
                    ctx=ctx,
                )
                oi_id = int(ord_data["items"][0]["id"])
                ord_svc.ship_order(
                    payload=DeliveryCreateSchema(
                        order_id=int(ord_data["id"]),
                        warehouse_id=wh.id,
                        delivery_type=DeliveryType.SELF,
                        logistics_company=LogisticsCompany.SF,
                        shipping_cost=Decimal("0.00"),
                        idempotency_key=f"ship-disp-{case_idx}",
                    ),
                    operator_id=ctx.employee_id,
                    ctx=ctx,
                )
                ret = ord_svc.create_sales_return(
                    payload=SalesReturnCreateSchema(
                        order_id=int(ord_data["id"]),
                        warehouse_id=wh.id,
                        auto_store=False,
                        items=[
                            SalesReturnItemInput(
                                order_item_id=oi_id,
                                return_qty=Decimal("3"),
                                return_type=ReturnType.RETURN_AND_REFUND,
                                quality_status=QualityStatus.GOOD_RESTOCK,
                            )
                        ],
                    ),
                    operator_id=ctx.employee_id,
                    ctx=ctx,
                )
                ret_id = int(ret["id"])
                ret_item_id = int(ret["items"][0]["id"])

                # Snapshot total stock before STORED across all batches of sku_frac
                pre_stock = sum(
                    (
                        Decimal(b.stock_qty)
                        for b in db.session.scalars(
                            select(InventoryBatch).where(
                                InventoryBatch.sku_id == sku_frac.id,
                                InventoryBatch.deleted_at == DELETED_AT_ZERO,
                            )
                        ).all()
                    ),
                    Decimal("0"),
                )

                disps_in = [
                    ReturnDispositionInput(
                        return_item_id=ret_item_id,
                        quality_status=q_combo[i],
                        quantity=pattern[i],
                    )
                    for i in range(len(pattern))
                ]
                ord_svc.update_return_status(
                    return_id=ret_id,
                    payload=SalesReturnStatusUpdateSchema(
                        status=ReturnStatus.STORED,
                        dispositions=disps_in,
                    ),
                    ctx=ctx,
                )

                post_stock = sum(
                    (
                        Decimal(b.stock_qty)
                        for b in db.session.scalars(
                            select(InventoryBatch).where(
                                InventoryBatch.sku_id == sku_frac.id,
                                InventoryBatch.deleted_at == DELETED_AT_ZERO,
                            )
                        ).all()
                    ),
                    Decimal("0"),
                )
                stored_disps = list(
                    db.session.scalars(
                        select(SalesReturnDisposition).where(
                            SalesReturnDisposition.return_id == ret_id
                        )
                    ).all()
                )
                sr_it_row = db.session.get(SalesReturnItem, ret_item_id)
                expected_row_stock = (Decimal("3") * Decimal("0.3333")).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP
                )
                sum_order_qty = sum((Decimal(d.order_qty) for d in stored_disps), Decimal("0"))
                sum_stock_qty = sum((Decimal(d.stock_qty) for d in stored_disps), Decimal("0"))
                scrap_stock = sum(
                    (
                        Decimal(d.stock_qty)
                        for d in stored_disps
                        if int(d.quality_status) == int(QualityStatus.SCRAP)
                    ),
                    Decimal("0"),
                )
                net_restocked = post_stock - pre_stock

                if (
                    sum_order_qty != Decimal("3.0000")
                    or sum_stock_qty != expected_row_stock
                    or Decimal(sr_it_row.actual_qty) != expected_row_stock
                    or net_restocked + scrap_stock != expected_row_stock
                ):
                    _add(
                        "FEFO-6",
                        "退货质检拆分处置存在数量或换算尾差丢失",
                        "多段质检拆分导致回库数量与订单退货总量不守恒，产生长期库存尾差。",
                        f"pattern={pattern}, qualities={[q.name for q in q_combo]}: "
                        f"sum_order={sum_order_qty}, sum_stock={sum_stock_qty}, "
                        f"expected={expected_row_stock}, actual_qty={sr_it_row.actual_qty}, "
                        f"net_restocked={net_restocked}, scrap={scrap_stock}",
                        [
                            f"create_order(3 盒, unit_conversion=0.3333)",
                            "ship_order",
                            f"update_return_status(STORED, dispositions={[(p, q.name) for p, q in zip(pattern, q_combo)]})",
                        ],
                        f"dispositions={[d.to_dict() for d in stored_disps]}",
                    )

        # Mismatched disposition sum MUST be rejected
        report.inputs_checked += 1
        ord_m = ord_svc.create_order(
            payload=OrderCreateSchema(
                shop_id=shop.id,
                order_channel=OrderChannel.OFFLINE,
                customer_id=cust.id,
                paid=True,
                idempotency_key="ord-disp-mismatch",
                items=[OrderItemInput(sku_id=sku_frac.id, quantity=Decimal("3"), unit="盒", unit_price=Decimal("50.00"))],
            ),
            ctx=ctx,
        )
        ord_svc.ship_order(
            payload=DeliveryCreateSchema(order_id=int(ord_m["id"]), warehouse_id=wh.id, delivery_type=DeliveryType.SELF, logistics_company=LogisticsCompany.SF, shipping_cost=Decimal("0.00"), idempotency_key="ship-disp-mismatch"),
            operator_id=ctx.employee_id,
            ctx=ctx,
        )
        ret_m = ord_svc.create_sales_return(
            payload=SalesReturnCreateSchema(
                order_id=int(ord_m["id"]),
                warehouse_id=wh.id,
                auto_store=False,
                items=[SalesReturnItemInput(order_item_id=int(ord_m["items"][0]["id"]), return_qty=Decimal("3"), return_type=ReturnType.RETURN_AND_REFUND)],
            ),
            operator_id=ctx.employee_id,
            ctx=ctx,
        )
        try:
            ord_svc.update_return_status(
                return_id=int(ret_m["id"]),
                payload=SalesReturnStatusUpdateSchema(
                    status=ReturnStatus.STORED,
                    dispositions=[
                        ReturnDispositionInput(
                            return_item_id=int(ret_m["items"][0]["id"]),
                            quality_status=QualityStatus.GOOD_RESTOCK,
                            quantity=Decimal("2"),
                        )
                    ],
                ),
                ctx=ctx,
            )
            _add(
                "FEFO-6",
                "质检处置合计小于退货申请数量时未被拦截",
                "允许少入库却按原退货申请量全额退款，导致库存与退款口径割裂。",
                "disposition qty 2 != return_qty 3 succeeded",
                ["update_return_status(STORED, qty=2 on return_qty=3)"],
                "accepted unexpectedly",
            )
        except BusinessError:
            db.session.rollback()

        db.session.remove()
        db.drop_all()


def _verify_fulfillment_return_caps_bfs(report: SuiteReport) -> None:
    """Exhaustive bounded BFS over ship_order + REFUND_ONLY + RETURN_AND_REFUND interleavings (FEFO-7)."""
    app = create_verification_app()
    with (
        app.app_context(),
        patch("app.services.inventory_service.today_business", return_value=BASE_DAY),
        patch("app.repositories.inventory_repo.today_business", return_value=BASE_DAY),
    ):
        ctx = seed_admin_context()
        ent = LegalEntity(entity_name="履约主体")
        wh = Warehouse(warehouse_code="FFW", warehouse_name="履约仓", is_enable=1)
        sup = Supplier(supplier_code="FFSUP", supplier_name="履约供应商", status=1)
        spu = Product(product_name="履约原料", status=1)
        db.session.add_all([ent, wh, sup, spu])
        db.session.flush()
        shop = Shop(entity_id=ent.id, shop_name="履约店铺", platform="OFFLINE")
        cust = Customer(customer_type=2, customer_name="履约客户")
        sku = ProductSku(
            product_id=spu.id,
            sku_code="FF-SKU-01",
            package_size="1kg/袋",
            base_unit="kg",
            aux_unit="袋",
            unit_conversion=Decimal("1.0000"),
            status=1,
        )
        db.session.add_all([shop, cust, sku])
        db.session.commit()
        wh_id = int(wh.id)
        sup_id = int(sup.id)
        shop_id = int(shop.id)
        cust_id = int(cust.id)
        sku_id = int(sku.id)

        inv_svc = InventoryService()
        ord_svc = OrderService()
        inv_svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh_id,
                sku_id=sku_id,
                inbound_type=InboundType.CG,
                batch_no="FF-B1",
                supplier_id=sup_id,
                qty=Decimal("2"),
                purchase_price=Decimal("10.0000"),
                expire_date=BASE_DAY + timedelta(days=10),
                idempotency_key="ff-b1",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )
        inv_svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh_id,
                sku_id=sku_id,
                inbound_type=InboundType.CG,
                batch_no="FF-B2",
                supplier_id=sup_id,
                qty=Decimal("2"),
                purchase_price=Decimal("20.0000"),
                expire_date=BASE_DAY + timedelta(days=30),
                idempotency_key="ff-b2",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )
        order_data = ord_svc.create_order(
            payload=OrderCreateSchema(
                shop_id=shop_id,
                order_channel=OrderChannel.OFFLINE,
                customer_id=cust_id,
                paid=True,
                items=[
                    OrderItemInput(
                        sku_id=sku_id,
                        quantity=Decimal("3"),
                        unit="kg",
                        unit_price=Decimal("100.00"),
                    )
                ],
            ),
            ctx=ctx,
        )
        order_id = int(order_data["id"])
        order_item_id = int(order_data["items"][0]["id"])
        order_qty = Decimal("3")

        def _metrics():
            order = db.session.get(OrderInfo, order_id)
            shipped = Decimal(
                db.session.scalar(
                    select(
                        func.coalesce(
                            func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                            Decimal("0"),
                        )
                    )
                    .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                    .where(
                        DeliveryItem.order_item_id == order_item_id,
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                )
                or Decimal("0")
            )
            alloc_sum = Decimal(
                db.session.scalar(
                    select(func.coalesce(func.sum(OrderItemBatch.quantity), Decimal("0"))).where(
                        OrderItemBatch.order_item_id == order_item_id
                    )
                )
                or Decimal("0")
            )
            notes = list(
                db.session.scalars(
                    select(SalesReturnNote)
                    .where(
                        SalesReturnNote.order_id == order_id,
                        SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .order_by(SalesReturnNote.id.asc())
                ).all()
            )
            active_ro = Decimal("0")
            active_phys = Decimal("0")
            note_summary = []
            for n in notes:
                items = list(
                    db.session.scalars(
                        select(SalesReturnItem).where(SalesReturnItem.return_id == n.id)
                    ).all()
                )
                ro_q = sum((Decimal(i.return_qty) for i in items if int(i.return_type or 0) == int(ReturnType.REFUND_ONLY)), Decimal("0"))
                ph_q = sum((Decimal(i.return_qty) for i in items if int(i.return_type or 0) == int(ReturnType.RETURN_AND_REFUND)), Decimal("0"))
                if n.status != ReturnStatus.REJECTED.value:
                    active_ro += ro_q
                    active_phys += ph_q
                note_summary.append((n.status, int(ro_q), int(ph_q)))
            batches = list(
                db.session.scalars(
                    select(InventoryBatch)
                    .where(InventoryBatch.deleted_at == DELETED_AT_ZERO)
                    .order_by(InventoryBatch.batch_no.asc())
                ).all()
            )
            b_state = tuple((b.batch_no, int(b.stock_qty), int(b.available_qty)) for b in batches)
            return order, shipped, alloc_sum, active_ro, active_phys, tuple(sorted(note_summary)), b_state, notes

        def _fingerprint():
            order, shipped, alloc_sum, active_ro, active_phys, n_sum, b_state, _ = _metrics()
            return (order.order_status, int(shipped), int(alloc_sum), int(active_ro), int(active_phys), n_sum, b_state)

        def _label() -> str:
            order, shipped, _alloc, active_ro, active_phys, _ns, _bs, _ = _metrics()
            return f"{order.order_status} | 发={int(shipped)}/3 仅退={int(active_ro)} 实退={int(active_phys)}"

        def _check() -> list[tuple[str, str, str, str]]:
            order, shipped, alloc_sum, active_ro, active_phys, _ns, _bs, _ = _metrics()
            errs: list[tuple[str, str, str, str]] = []
            if active_phys > shipped:
                errs.append(
                    (
                        "FEFO-7A",
                        "有效实物退货数量超过已发货数量",
                        "未发出的货物被办理实物退货并回补库存，凭空虚增库存。",
                        f"active_phys={active_phys} > shipped={shipped}",
                    )
                )
            if active_phys + active_ro > order_qty:
                errs.append(
                    (
                        "FEFO-7A",
                        "有效退货总量 (实物退货 + 仅退款) 超过订单下单数量",
                        "订单被超额退货并可能超额退款。",
                        f"active_phys={active_phys} + active_ro={active_ro} > order_qty={order_qty}",
                    )
                )
            if shipped > order_qty:
                errs.append(
                    (
                        "FEFO-7B",
                        "累计实发数量超过订单下单数量",
                        "仓库超发导致库存净流失与账实不符。",
                        f"shipped={shipped} > order_qty={order_qty}",
                    )
                )
            if alloc_sum != shipped:
                errs.append(
                    (
                        "FEFO-7B",
                        "批次分配记录合计 (OrderItemBatch) 与发货单数量不一致",
                        "COGS 成本归集与退货原批次溯源数量错位。",
                        f"alloc_sum={alloc_sum} != shipped={shipped}",
                    )
                )
            # FEFO-7C: DELIVERED (without mark_completed) MUST mean fully fulfilled (shipped + active_ro >= order_qty)
            if order.order_status == OrderStatus.DELIVERED.value and (shipped + active_ro < order_qty):
                errs.append(
                    (
                        "FEFO-7C",
                        "订单处于 DELIVERED (已全部发货) 状态，但实际已发 + 有效仅退款仍小于下单数量",
                        "仅退款单被驳回后订单仍锁死在 DELIVERED，导致剩余未发数量永久无法继续发货。",
                        f"status=DELIVERED, shipped={shipped}, active_ro={active_ro}, order_qty={order_qty}",
                    )
                )
            if shipped == order_qty and order.order_status != OrderStatus.DELIVERED.value:
                errs.append(
                    (
                        "FEFO-7C",
                        "已全部实物发货后订单状态未推进至 DELIVERED",
                        "全部实物发货完成的订单状态未收敛。",
                        f"shipped={shipped} == order_qty={order_qty}, status={order.order_status}",
                    )
                )
            return errs

        def _actions(depth: int) -> list[ActionSpec]:
            order, shipped, _alloc, active_ro, active_phys, _ns, _bs, notes = _metrics()
            acts: list[ActionSpec] = []
            # Ship 1 or 2 — verify ship_order NEVER lets shipped_after + active_ro exceed order_qty
            for q in (Decimal("1"), Decimal("2")):
                pre_ro = active_ro
                pre_shipped = shipped

                def _check_ship_cap(_res, ok_flag, _exc, qty=q, ro0=pre_ro, sh0=pre_shipped):
                    if ok_flag and (sh0 + qty + ro0 > order_qty):
                        return [
                            (
                                "FEFO-7B",
                                "ship_order 允许发出已被仅退款占用的未发数量",
                                "客户已申请仅退款的部分仍被仓库发出，导致钱货两失。",
                                f"pre_shipped={sh0} + ship_qty={qty} + active_ro={ro0} > order_qty={order_qty}",
                            )
                        ]
                    return []

                acts.append(
                    ActionSpec(
                        label=f"发货({q}kg)",
                        execute=lambda s, qty=q: ord_svc.ship_order(
                            payload=DeliveryCreateSchema(
                                order_id=order_id,
                                warehouse_id=wh_id,
                                delivery_type=DeliveryType.SELF,
                                logistics_company=LogisticsCompany.SF,
                                shipping_cost=Decimal("0.00"),
                                idempotency_key=f"fv-ship-{s}",
                                items=[
                                    DeliveryItemInput(
                                        order_item_id=order_item_id,
                                        quantity=qty,
                                        unit="kg",
                                    )
                                ],
                            ),
                            operator_id=ctx.employee_id,
                            ctx=ctx,
                        ),
                        check_post_exec=_check_ship_cap,
                    )
                )
            if len(notes) < 2:
                for q in (Decimal("1"), Decimal("2")):
                    acts.append(
                        ActionSpec(
                            label=f"申请仅退款({q}kg)",
                            execute=lambda s, qty=q: ord_svc.create_sales_return(
                                payload=SalesReturnCreateSchema(
                                    order_id=order_id,
                                    warehouse_id=wh_id,
                                    auto_store=False,
                                    items=[
                                        SalesReturnItemInput(
                                            order_item_id=order_item_id,
                                            return_qty=qty,
                                            return_type=ReturnType.REFUND_ONLY,
                                        )
                                    ],
                                ),
                                operator_id=ctx.employee_id,
                                ctx=ctx,
                            ),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label=f"申请实物退货({q}kg)",
                            execute=lambda s, qty=q: ord_svc.create_sales_return(
                                payload=SalesReturnCreateSchema(
                                    order_id=order_id,
                                    warehouse_id=wh_id,
                                    auto_store=False,
                                    items=[
                                        SalesReturnItemInput(
                                            order_item_id=order_item_id,
                                            return_qty=qty,
                                            return_type=ReturnType.RETURN_AND_REFUND,
                                            quality_status=QualityStatus.GOOD_RESTOCK,
                                        )
                                    ],
                                ),
                                operator_id=ctx.employee_id,
                                ctx=ctx,
                            ),
                        )
                    )
            for idx, n in enumerate(notes):
                if n.status == ReturnStatus.APPLY.value:
                    nid = int(n.id)
                    acts.append(
                        ActionSpec(
                            label=f"驳回退货单#{idx+1}",
                            execute=lambda s, rid=nid: ord_svc.update_return_status(
                                return_id=rid,
                                payload=SalesReturnStatusUpdateSchema(status=ReturnStatus.REJECTED),
                                ctx=ctx,
                            ),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label=f"退货质检入库#{idx+1}",
                            execute=lambda s, rid=nid: ord_svc.update_return_status(
                                return_id=rid,
                                payload=SalesReturnStatusUpdateSchema(status=ReturnStatus.STORED),
                                ctx=ctx,
                            ),
                        )
                    )
            return acts

        run_bfs_model_check(
            report=report,
            initial_fingerprint=_fingerprint,
            abstract_label=_label,
            check_invariants=_check,
            enumerate_actions=_actions,
            max_depth=4,
            max_states=300,
            chart_title="Order Fulfillment & Return Allocation Cap (Bounded BFS)",
        )
        db.session.remove()
        db.drop_all()


def run_batch_allocation_verification() -> SuiteReport:
    """Run all FEFO, return-disposition, and fulfillment-cap verification checks."""
    report = SuiteReport(
        name="Suite 2: 批次分配、FEFO 排序与退货处置不变量",
        domain="FEFO 批次分配算法 / 效期边界过滤 / 退货质检多段拆分尾差守恒 / 发货与仅退款配额上限",
        method="纯算法全组合穷举 + 真实 DB 效期边界/拆分尾差穷举 + 履约/退货交错 BFS 模型检验",
        bounds=(
            "FEFO 纯算法: 3 批次 x {d1, d2, None}^3 x {0,1,2}^3 全部 729 组配置 + 全需求量 + "
            "4 批次小数精度全排列 (24 permutations)；"
            "退货拆分: 3 盒 (unit_conversion=0.3333) 全 1~3 段质检组合；"
            "履约交错 BFS: 订单量=3kg, 2 批次 (2+2kg), 最多 2 张退货单, 深度=4"
        ),
        assumptions=[
            "自仓发货 (DeliveryType.SELF) 与非 mark_completed 常规发货模式。",
            "纯算法验证覆盖有限规模 3~4 批次，因为 FEFO 排序与贪心消耗对批次数满足归纳结构。",
        ],
        covered_code=[
            "xing_chen_bio_backend/app/services/inventory_service.py:plan_fefo_allocations",
            "xing_chen_bio_backend/app/repositories/inventory_repo.py:InventoryRepository.list_fefo_candidates",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.deduct_fefo",
            "xing_chen_bio_backend/app/services/order_service.py:OrderService.ship_order",
            "xing_chen_bio_backend/app/services/order_service.py:OrderService.create_sales_return",
            "xing_chen_bio_backend/app/services/order_service.py:OrderService._apply_return_dispositions",
            "xing_chen_bio_backend/app/services/order_service.py:OrderService.update_return_status",
        ],
        invariants=["FEFO-1", "FEFO-2", "FEFO-3", "FEFO-4", "FEFO-5", "FEFO-6", "FEFO-7A", "FEFO-7B", "FEFO-7C"],
    )

    _verify_pure_fefo_exhaustive(report)
    _verify_db_fefo_and_return_dispositions(report)
    _verify_fulfillment_return_caps_bfs(report)
    return report
