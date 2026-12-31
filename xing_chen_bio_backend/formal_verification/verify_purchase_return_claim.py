"""Formal verification Suite 4: Purchase Return State Machine & Supplier Claim Conservation.

Directly model-checks `PurchaseReturnService` via bounded explicit-state BFS over
real SQLAlchemy tables (`purchase_return_order`, `purchase_return_item`,
`supplier_claim`, `supplier_claim_settlement`, `inventory_batch`, `inventory_log`)
plus deterministic idempotency and terminal-state checks.

Usage:
    cd xing_chen_bio_backend && python3 -m formal_verification.verify_purchase_return_claim
    cd xing_chen_bio_backend && python3 -m formal_verification.verify_purchase_return_claim --emit-mermaid /tmp/erp_fv_charts
"""

from __future__ import annotations

import argparse
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import func, select

from app.core.constants import (
    ClaimSettleMethod,
    DELETED_AT_ZERO,
    InboundType,
    InventoryRefType,
    PurchaseReturnStatus,
    SupplierClaimStatus,
    SupplierClaimType,
)
from app.core.exceptions import BusinessError, ConflictError
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.org import Warehouse
from app.models.partner import Supplier
from app.models.product import Product, ProductSku
from app.models.purchase import (
    PurchaseReturnOrder,
    SupplierClaim,
    SupplierClaimSettlement,
)
from app.schemas.inventory import BatchInboundSchema
from app.schemas.purchase import (
    PurchaseReturnCreateSchema,
    PurchaseReturnItemInput,
    PurchaseReturnReceiveSchema,
    PurchaseReturnShipSchema,
    SupplierClaimCreateSchema,
    SupplierClaimSettleSchema,
)
from app.services.inventory_service import InventoryService
from app.services.purchase_return_service import PurchaseReturnService
from app.utils.date_util import today_business

from formal_verification.engine import (
    ActionSpec,
    Counterexample,
    SuiteReport,
    create_verification_app,
    run_bfs_model_check,
    seed_admin_context,
)

_PRE_SHIP_STATUSES = {
    PurchaseReturnStatus.PENDING_APPROVAL.value,
    PurchaseReturnStatus.APPROVED.value,
    PurchaseReturnStatus.REJECTED.value,
    PurchaseReturnStatus.CANCELLED.value,
}
_POST_SHIP_STATUSES = {
    PurchaseReturnStatus.SHIPPED.value,
    PurchaseReturnStatus.RECEIVED.value,
    PurchaseReturnStatus.CLOSED.value,
}


def _snapshot_tables() -> tuple[Any, ...]:
    batches = db.session.scalars(
        select(InventoryBatch)
        .where(InventoryBatch.deleted_at == DELETED_AT_ZERO)
        .order_by(InventoryBatch.id.asc())
    ).all()
    logs = db.session.scalars(select(InventoryLog).order_by(InventoryLog.id.asc())).all()
    returns = db.session.scalars(
        select(PurchaseReturnOrder)
        .where(PurchaseReturnOrder.deleted_at == DELETED_AT_ZERO)
        .order_by(PurchaseReturnOrder.id.asc())
    ).all()
    claims = db.session.scalars(
        select(SupplierClaim)
        .where(SupplierClaim.deleted_at == DELETED_AT_ZERO)
        .order_by(SupplierClaim.id.asc())
    ).all()
    settlements = db.session.scalars(
        select(SupplierClaimSettlement).order_by(SupplierClaimSettlement.id.asc())
    ).all()
    return (
        tuple(
            (b.id, Decimal(b.stock_qty), Decimal(b.available_qty), Decimal(b.locked_qty))
            for b in batches
        ),
        tuple(
            (l.id, l.batch_id, Decimal(l.before_qty), Decimal(l.change_qty), Decimal(l.after_qty), l.ref_type, l.ref_id)
            for l in logs
        ),
        tuple((r.id, r.status, Decimal(r.total_qty)) for r in returns),
        tuple((c.id, c.status, Decimal(c.amount), Decimal(c.settled_amount)) for c in claims),
        tuple((s.id, s.claim_id, Decimal(s.amount)) for s in settlements),
    )


def _check_invariants(batch_id: int) -> list[tuple[str, str, str, str]]:
    violations: list[tuple[str, str, str, str]] = []

    batch = db.session.get(InventoryBatch, batch_id)
    assert batch is not None
    stock = Decimal(batch.stock_qty)
    avail = Decimal(batch.available_qty)
    locked = Decimal(batch.locked_qty)

    # PRC-2: Batch conservation, log ledger chain, and locked-first deduction
    if stock < 0 or avail < 0 or locked < 0 or stock != avail + locked:
        violations.append(
            (
                "PRC-2",
                "退供后批次库存三元守恒 (stock = available + locked >= 0) 被破坏",
                "退供出库造成负库存或账面与可售/锁定库存不一致。",
                f"batch={batch.batch_no}: stock={stock}, available={avail}, locked={locked}",
            )
        )
    if stock <= Decimal("1") and locked > Decimal("0"):
        violations.append(
            (
                "PRC-2",
                "退供出库未优先扣减次品锁定库存 (locked_qty)",
                "未先消耗隔离锁定量而提前扣除了良品可售库存。",
                f"batch={batch.batch_no}: stock={stock}, available={avail}, locked={locked}",
            )
        )

    logs = list(
        db.session.scalars(
            select(InventoryLog)
            .where(InventoryLog.batch_id == batch_id)
            .order_by(InventoryLog.id.asc())
        ).all()
    )
    running = Decimal("0")
    for idx, lg in enumerate(logs):
        before_q = Decimal(lg.before_qty)
        change_q = Decimal(lg.change_qty)
        after_q = Decimal(lg.after_qty)
        if before_q + change_q != after_q or before_q != running:
            violations.append(
                (
                    "PRC-2",
                    "退供批次库存流水链断裂或前后结存不等",
                    "库存台账无法对账溯源。",
                    f"log#{idx}: before={before_q}, change={change_q}, after={after_q}, expected_before={running}",
                )
            )
            break
        running = after_q
    else:
        if running != stock:
            violations.append(
                (
                    "PRC-2",
                    "退供批次库存流水累计与当前账面库存不相等",
                    "流水汇总无法还原批次余额。",
                    f"sum(logs)={running} != stock={stock}",
                )
            )

    # PRC-1: PurchaseReturnOrder timestamps and exact-once outbound stock deduction
    returns = list(
        db.session.scalars(
            select(PurchaseReturnOrder)
            .where(PurchaseReturnOrder.deleted_at == DELETED_AT_ZERO)
            .order_by(PurchaseReturnOrder.id.asc())
        ).all()
    )
    return_by_id = {int(r.id): r for r in returns}

    for r in returns:
        out_sum = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(InventoryLog.change_qty), Decimal("0"))).where(
                    InventoryLog.ref_type == InventoryRefType.PURCHASE_RETURN.value,
                    InventoryLog.ref_id == r.id,
                )
            )
            or Decimal("0")
        )
        if r.status in _PRE_SHIP_STATUSES:
            if out_sum != Decimal("0"):
                violations.append(
                    (
                        "PRC-1",
                        f"未出库退供单 ({r.status}) 产生了退供库存扣减",
                        "退供单尚未出库或已取消/驳回却已扣减实物库存。",
                        f"return_no={r.return_no}, status={r.status}, out_sum={out_sum}",
                    )
                )
            if r.shipped_at is not None or r.received_at is not None or r.closed_at is not None:
                violations.append(
                    (
                        "PRC-1",
                        f"未出库退供单 ({r.status}) 带有出库/签收/结案时间戳",
                        "退供单状态与时间轨迹矛盾。",
                        f"return_no={r.return_no}, shipped_at={r.shipped_at}, received_at={r.received_at}, closed_at={r.closed_at}",
                    )
                )
            if r.status == PurchaseReturnStatus.APPROVED.value and r.approved_at is None:
                violations.append(
                    (
                        "PRC-1",
                        "已批准退供单缺少 approved_at 时间戳",
                        "审批审计时间缺失。",
                        f"return_no={r.return_no}",
                    )
                )
            if r.status == PurchaseReturnStatus.CANCELLED.value and r.cancelled_at is None:
                violations.append(
                    (
                        "PRC-1",
                        "已取消退供单缺少 cancelled_at 时间戳",
                        "取消审计时间缺失。",
                        f"return_no={r.return_no}",
                    )
                )
        elif r.status in _POST_SHIP_STATUSES:
            expected_out = -Decimal(r.total_qty)
            if out_sum != expected_out:
                violations.append(
                    (
                        "PRC-1",
                        f"已出库退供单 ({r.status}) 扣库总量与单据明细不等",
                        "退供单漏扣或重复扣减批次库存。",
                        f"return_no={r.return_no}, status={r.status}, out_sum={out_sum}, expected={expected_out}",
                    )
                )
            if r.shipped_at is None:
                violations.append(
                    (
                        "PRC-1",
                        f"已出库退供单 ({r.status}) 缺少 shipped_at 时间戳",
                        "出库时间缺失。",
                        f"return_no={r.return_no}",
                    )
                )
            if r.status in (PurchaseReturnStatus.RECEIVED.value, PurchaseReturnStatus.CLOSED.value) and r.received_at is None:
                violations.append(
                    (
                        "PRC-1",
                        f"已签收/结案退供单 ({r.status}) 缺少 received_at 时间戳",
                        "签收时间缺失。",
                        f"return_no={r.return_no}",
                    )
                )
            if r.status == PurchaseReturnStatus.CLOSED.value and r.closed_at is None:
                violations.append(
                    (
                        "PRC-1",
                        "已结案退供单缺少 closed_at 时间戳",
                        "结案时间缺失。",
                        f"return_no={r.return_no}",
                    )
                )

    # PRC-3 & PRC-5: SupplierClaim settlement conservation & cross-document consistency
    claims = list(
        db.session.scalars(
            select(SupplierClaim)
            .where(SupplierClaim.deleted_at == DELETED_AT_ZERO)
            .order_by(SupplierClaim.id.asc())
        ).all()
    )
    for c in claims:
        amt = Decimal(c.amount)
        settled = Decimal(c.settled_amount)
        sum_rows = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(SupplierClaimSettlement.amount), Decimal("0.00"))).where(
                    SupplierClaimSettlement.claim_id == c.id
                )
            )
            or Decimal("0.00")
        )
        if settled < Decimal("0.00") or settled > amt or settled != sum_rows:
            violations.append(
                (
                    "PRC-3",
                    "索赔核销总额越界或与核销明细流水汇总不一致",
                    "向供应商超额扣款或索赔台账与流水脱节。",
                    f"claim_no={c.claim_no}, amount={amt}, settled={settled}, sum(settlements)={sum_rows}",
                )
            )
        if c.status == SupplierClaimStatus.OPEN.value and (settled != Decimal("0.00") or c.settled_at is not None):
            violations.append(
                (
                    "PRC-3",
                    "OPEN 待核销索赔单出现了非零核销额或结清时间",
                    "索赔状态机与核销余额矛盾。",
                    f"claim_no={c.claim_no}, settled={settled}, settled_at={c.settled_at}",
                )
            )
        elif c.status == SupplierClaimStatus.PARTIAL.value and not (Decimal("0.00") < settled < amt and c.settled_at is None):
            violations.append(
                (
                    "PRC-3",
                    "PARTIAL 部分核销索赔单余额未处于 (0, amount) 或提前写入 settled_at",
                    "部分核销状态判定错误。",
                    f"claim_no={c.claim_no}, amount={amt}, settled={settled}, settled_at={c.settled_at}",
                )
            )
        elif c.status == SupplierClaimStatus.SETTLED.value and (settled != amt or c.settled_at is None):
            violations.append(
                (
                    "PRC-3",
                    "SETTLED 已结清索赔单未足额核销或缺少 settled_at",
                    "索赔未收齐款项却被标记结清，造成应收漏追。",
                    f"claim_no={c.claim_no}, amount={amt}, settled={settled}, settled_at={c.settled_at}",
                )
            )
        elif c.status == SupplierClaimStatus.CANCELLED.value and (settled != Decimal("0.00") or c.settled_at is not None):
            violations.append(
                (
                    "PRC-3",
                    "已发生核销的索赔单被作废为 CANCELLED",
                    "已实际扣款/收款的财务索赔被静默作废导致对账失真。",
                    f"claim_no={c.claim_no}, settled={settled}, settled_at={c.settled_at}",
                )
            )

        # PRC-5: Cross-document lifecycle consistency with linked PurchaseReturnOrder
        if c.purchase_return_id is not None and c.status != SupplierClaimStatus.CANCELLED.value:
            linked_ret = return_by_id.get(int(c.purchase_return_id))
            if linked_ret is not None and linked_ret.status in (
                PurchaseReturnStatus.CANCELLED.value,
                PurchaseReturnStatus.REJECTED.value,
            ):
                violations.append(
                    (
                        "PRC-5",
                        f"有效/已核销索赔单 ({c.status}) 指向已{('取消' if linked_ret.status == PurchaseReturnStatus.CANCELLED.value else '驳回')}的退供单",
                        "退供单已被驳回或取消、实物未退给供应商，但关联索赔仍有效甚至已扣款，导致无依据向供应商索赔。",
                        f"claim_no={c.claim_no}(status={c.status}, settled={settled}) -> return_no={linked_ret.return_no}(status={linked_ret.status})",
                    )
                )

    return violations


def _seed_base_context() -> tuple[int, int, int, int, int]:
    ctx = seed_admin_context()
    wh = Warehouse(warehouse_code="FVPRW", warehouse_name="退供验证仓", is_enable=1)
    sup = Supplier(supplier_code="FVPRS", supplier_name="退供验证供应商", status=1)
    spu = Product(product_name="退供验证原料", status=1)
    db.session.add_all([wh, sup, spu])
    db.session.flush()
    sku = ProductSku(
        product_id=spu.id,
        sku_code="FV-PR-SKU-01",
        package_size="1kg/袋",
        base_unit="kg",
        aux_unit="袋",
        unit_conversion=Decimal("1.0000"),
        status=1,
    )
    db.session.add(sku)
    db.session.commit()

    inv_svc = InventoryService()
    b_dict = inv_svc.inbound_batch(
        payload=BatchInboundSchema(
            warehouse_id=wh.id,
            sku_id=sku.id,
            inbound_type=InboundType.CG,
            batch_no="LOT-PR",
            supplier_id=sup.id,
            qty=Decimal("2.0000"),
            purchase_price=Decimal("50.0000"),
            expire_date=today_business() + timedelta(days=90),
            idempotency_key="fv-pr-seed",
        ),
        operator_id=ctx.employee_id,
        commit=True,
    )
    batch_id = int(b_dict["id"])
    inv_svc.lock_batch(
        batch_id=batch_id,
        qty=Decimal("1.0000"),
        operator_id=ctx.employee_id,
        remark="质检异常冻结",
        commit=True,
    )
    return int(ctx.employee_id or 0), int(wh.id), int(sup.id), int(sku.id), batch_id


def _verify_bfs(report: SuiteReport) -> None:
    app = create_verification_app()
    with app.app_context():
        op_id, wh_id, sup_id, sku_id, batch_id = _seed_base_context()
        svc = PurchaseReturnService()

        def _get_docs():
            returns = list(
                db.session.scalars(
                    select(PurchaseReturnOrder)
                    .where(PurchaseReturnOrder.deleted_at == DELETED_AT_ZERO)
                    .order_by(PurchaseReturnOrder.id.asc())
                ).all()
            )
            claims = list(
                db.session.scalars(
                    select(SupplierClaim)
                    .where(SupplierClaim.deleted_at == DELETED_AT_ZERO)
                    .order_by(SupplierClaim.id.asc())
                ).all()
            )
            return returns, claims

        def _fingerprint():
            b = db.session.get(InventoryBatch, batch_id)
            assert b is not None
            returns, claims = _get_docs()
            return (
                (str(Decimal(b.stock_qty)), str(Decimal(b.available_qty)), str(Decimal(b.locked_qty))),
                tuple((r.status, str(Decimal(r.total_qty))) for r in returns),
                tuple((c.status, str(Decimal(c.settled_amount))) for c in claims),
            )

        def _label() -> str:
            b = db.session.get(InventoryBatch, batch_id)
            assert b is not None
            returns, claims = _get_docs()
            r_part = ",".join(f"PR{i+1}:{r.status[:4]}" for i, r in enumerate(returns)) or "noPR"
            c_part = ",".join(
                f"C{i+1}:{c.status[:4]}({int(Decimal(c.settled_amount))})"
                for i, c in enumerate(claims)
            ) or "noC"
            return f"B({Decimal(b.available_qty)}a/{Decimal(b.locked_qty)}l) {r_part} {c_part}"

        def _enumerate_actions(_depth: int) -> list[ActionSpec]:
            returns, claims = _get_docs()
            acts: list[ActionSpec] = []

            if len(returns) == 0:
                acts.append(
                    ActionSpec(
                        label="新建退供单PR1(1.5kg)",
                        execute=lambda s: svc.create_return(
                            payload=PurchaseReturnCreateSchema(
                                supplier_id=sup_id,
                                warehouse_id=wh_id,
                                return_reason="次品退供",
                                items=[
                                    PurchaseReturnItemInput(
                                        sku_id=sku_id,
                                        batch_id=batch_id,
                                        quantity=Decimal("1.5000"),
                                    )
                                ],
                            ),
                            operator_id=op_id,
                        ),
                    )
                )
            elif len(returns) == 1:
                acts.append(
                    ActionSpec(
                        label="新建竞争退供单PR2(1.0kg)",
                        execute=lambda s: svc.create_return(
                            payload=PurchaseReturnCreateSchema(
                                supplier_id=sup_id,
                                warehouse_id=wh_id,
                                return_reason="同批竞争退供",
                                items=[
                                    PurchaseReturnItemInput(
                                        sku_id=sku_id,
                                        batch_id=batch_id,
                                        quantity=Decimal("1.0000"),
                                    )
                                ],
                            ),
                            operator_id=op_id,
                        ),
                    )
                )

            for idx, r in enumerate(returns, start=1):
                rid = int(r.id)
                tag = f"PR{idx}"
                if r.status == PurchaseReturnStatus.PENDING_APPROVAL.value:
                    acts.append(
                        ActionSpec(
                            label=f"审批通过{tag}",
                            execute=lambda s, target_id=rid: svc.approve_return(
                                return_id=target_id, operator_id=op_id
                            ),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label=f"驳回{tag}",
                            execute=lambda s, target_id=rid: svc.reject_return(
                                return_id=target_id, reason="质检复核不退", operator_id=op_id
                            ),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label=f"取消{tag}",
                            execute=lambda s, target_id=rid: svc.cancel_return(
                                return_id=target_id, reason="撤销退供", operator_id=op_id
                            ),
                        )
                    )
                elif r.status == PurchaseReturnStatus.APPROVED.value:
                    acts.append(
                        ActionSpec(
                            label=f"{tag}退供出库",
                            execute=lambda s, target_id=rid: svc.ship_return(
                                return_id=target_id,
                                payload=PurchaseReturnShipSchema(
                                    logistics_company="顺丰",
                                    tracking_no=f"SF-FV-{s}",
                                ),
                                operator_id=op_id,
                            ),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label=f"取消已批准{tag}",
                            execute=lambda s, target_id=rid: svc.cancel_return(
                                return_id=target_id, reason="出库前取消", operator_id=op_id
                            ),
                        )
                    )
                elif r.status == PurchaseReturnStatus.SHIPPED.value:
                    acts.append(
                        ActionSpec(
                            label=f"供应商签收{tag}",
                            execute=lambda s, target_id=rid: svc.receive_return(
                                return_id=target_id,
                                payload=PurchaseReturnReceiveSchema(receive_remark="已签收"),
                                operator_id=op_id,
                            ),
                        )
                    )
                elif r.status == PurchaseReturnStatus.RECEIVED.value:
                    acts.append(
                        ActionSpec(
                            label=f"结案{tag}",
                            execute=lambda s, target_id=rid: svc.close_return(
                                return_id=target_id, operator_id=op_id
                            ),
                        )
                    )

            # Create linked SupplierClaim against PR1 in any reachable state of PR1
            if returns and len(claims) == 0:
                pr1_id = int(returns[0].id)
                acts.append(
                    ActionSpec(
                        label="关联PR1新建索赔C1(100元)",
                        execute=lambda s, target_pr=pr1_id: svc.create_claim(
                            payload=SupplierClaimCreateSchema(
                                supplier_id=sup_id,
                                purchase_return_id=target_pr,
                                claim_type=SupplierClaimType.DEDUCT,
                                amount=Decimal("100.00"),
                                reason="退供质量索赔",
                            ),
                            operator_id=op_id,
                        ),
                    )
                )

            if claims:
                c1 = claims[0]
                cid = int(c1.id)
                for amt_val, amt_label in (
                    (Decimal("60.00"), "60"),
                    (Decimal("40.00"), "40"),
                    (Decimal("100.00"), "100"),
                ):
                    acts.append(
                        ActionSpec(
                            label=f"核销C1({amt_label}元)",
                            execute=lambda s, target_cid=cid, a=amt_val: svc.settle_claim(
                                claim_id=target_cid,
                                payload=SupplierClaimSettleSchema(
                                    amount=a,
                                    method=ClaimSettleMethod.PURCHASE_DEDUCT,
                                    ref_no=f"DED-{s}",
                                    idempotency_key=f"fv-claim-{s}",
                                ),
                                operator_id=op_id,
                            ),
                        )
                    )
                acts.append(
                    ActionSpec(
                        label="作废C1",
                        execute=lambda s, target_cid=cid: svc.cancel_claim(
                            claim_id=target_cid, operator_id=op_id
                        ),
                    )
                )

            return acts

        run_bfs_model_check(
            report=report,
            initial_fingerprint=_fingerprint,
            abstract_label=_label,
            check_invariants=lambda: _check_invariants(batch_id),
            enumerate_actions=_enumerate_actions,
            rollback_snapshot_fn=_snapshot_tables,
            max_depth=5,
            max_states=400,
            chart_title="Purchase Return & Supplier Claim Lifecycle (Bounded BFS)",
        )
        db.session.remove()
        db.drop_all()


def _verify_idempotency_and_terminal_guards(report: SuiteReport) -> None:
    app = create_verification_app()
    with app.app_context():
        op_id, wh_id, sup_id, sku_id, batch_id = _seed_base_context()
        svc = PurchaseReturnService()

        # 1. Explicit idempotency retry & conflict check on settle_claim
        claim = svc.create_claim(
            payload=SupplierClaimCreateSchema(
                supplier_id=sup_id,
                claim_type=SupplierClaimType.DEDUCT,
                amount=Decimal("100.00"),
                reason="幂等验证",
            ),
            operator_id=op_id,
        )
        cid = int(claim["id"])

        svc.settle_claim(
            claim_id=cid,
            payload=SupplierClaimSettleSchema(
                amount=Decimal("40.00"),
                method=ClaimSettleMethod.PURCHASE_DEDUCT,
                ref_no="IDEM-REF",
                idempotency_key="fv-idem-key-1",
            ),
            operator_id=op_id,
        )
        # Same key + same payload must be a no-op retry
        svc.settle_claim(
            claim_id=cid,
            payload=SupplierClaimSettleSchema(
                amount=Decimal("40.00"),
                method=ClaimSettleMethod.PURCHASE_DEDUCT,
                ref_no="IDEM-REF",
                idempotency_key="fv-idem-key-1",
            ),
            operator_id=op_id,
        )
        report.inputs_checked += 1
        c_row = db.session.get(SupplierClaim, cid)
        assert c_row is not None
        settle_cnt = int(
            db.session.scalar(
                select(func.count(SupplierClaimSettlement.id)).where(
                    SupplierClaimSettlement.claim_id == cid
                )
            )
            or 0
        )
        if Decimal(c_row.settled_amount) != Decimal("40.00") or settle_cnt != 1:
            report.violations.append(
                Counterexample(
                    invariant_id="PRC-4",
                    summary="同幂等键重试导致索赔重复核销",
                    harm="前端超时重试对同一笔索赔重复扣款。",
                    detail=f"settled={c_row.settled_amount}, settle_cnt={settle_cnt}",
                    steps=[
                        "新建 100 元索赔单",
                        "使用 idempotency_key='fv-idem-key-1' 核销 40 元",
                        "以相同幂等键与参数重放核销请求",
                    ],
                    final_state=f"settled={c_row.settled_amount}, count={settle_cnt}",
                )
            )

        # Same key + different amount must raise ConflictError
        report.inputs_checked += 1
        try:
            svc.settle_claim(
                claim_id=cid,
                payload=SupplierClaimSettleSchema(
                    amount=Decimal("30.00"),
                    method=ClaimSettleMethod.PURCHASE_DEDUCT,
                    ref_no="IDEM-REF",
                    idempotency_key="fv-idem-key-1",
                ),
                operator_id=op_id,
            )
            report.violations.append(
                Counterexample(
                    invariant_id="PRC-4",
                    summary="同幂等键不同金额未抛出 ConflictError",
                    harm="客户端错误复用幂等键时静默返回或二次入账。",
                    detail="未抛出 ConflictError",
                    steps=[
                        "以 idempotency_key='fv-idem-key-1' 核销 40 元",
                        "复用同一幂等键提交 30 元核销",
                    ],
                    final_state=f"settled={c_row.settled_amount}",
                )
            )
        except ConflictError:
            db.session.rollback()

        # 2. Double-ship on PurchaseReturnOrder must fail with BusinessError & zero extra deduction
        ret = svc.create_return(
            payload=PurchaseReturnCreateSchema(
                supplier_id=sup_id,
                warehouse_id=wh_id,
                items=[
                    PurchaseReturnItemInput(
                        sku_id=sku_id,
                        batch_id=batch_id,
                        quantity=Decimal("1.0000"),
                    )
                ],
            ),
            operator_id=op_id,
        )
        rid = int(ret["id"])
        svc.approve_return(return_id=rid, operator_id=op_id)
        svc.ship_return(
            return_id=rid,
            payload=PurchaseReturnShipSchema(logistics_company="顺丰", tracking_no="SF-1"),
            operator_id=op_id,
        )
        snap_before = _snapshot_tables()
        report.inputs_checked += 1
        try:
            svc.ship_return(
                return_id=rid,
                payload=PurchaseReturnShipSchema(logistics_company="顺丰", tracking_no="SF-2"),
                operator_id=op_id,
            )
            report.violations.append(
                Counterexample(
                    invariant_id="PRC-4",
                    summary="已出库退供单允许重复出库扣减库存",
                    harm="同一张退供单两次扣减批次库存造成账实不符。",
                    detail="第二次 ship_return 未抛出 BusinessError",
                    steps=["新建并审批退供单", "第一次出库", "第二次重复出库"],
                    final_state=str(_snapshot_tables()),
                )
            )
        except BusinessError:
            db.session.rollback()
            if _snapshot_tables() != snap_before:
                report.violations.append(
                    Counterexample(
                        invariant_id="PRC-1",
                        summary="重复出库失败后数据库状态未完整回滚",
                        harm="失败的重复出库留下脏数据或库存变动。",
                        detail="rollback snapshot mismatch",
                        steps=["新建并审批退供单", "第一次出库", "第二次重复出库失败"],
                        final_state=str(_snapshot_tables()),
                    )
                )

        db.session.remove()
        db.drop_all()


def run_purchase_return_claim_verification() -> SuiteReport:
    """Run bounded BFS + idempotency verification over PurchaseReturnService."""
    report = SuiteReport(
        name="Suite 4: 采购退供单状态机与供应商索赔核销不变量",
        domain="退供应商单审批/出库/签收/结案/取消/驳回 / 竞争批次扣库回滚 / 供应商索赔分次核销/作废/幂等",
        method="直连真实代码的有限状态空间穷举 BFS 模型检验 (Real-Code Explicit-State BFS) + 幂等边界检验",
        bounds=(
            "1 个批次 LOT-PR (stock=2kg: 1kg 锁定 + 1kg 可售), 最多 2 张竞争退供单 (1.5kg + 1.0kg) "
            "+ 1 张关联 PR1 的 100 元索赔单 (核销离散值 40/60/100 元), BFS 最大深度=5, 状态上限=400"
        ),
        assumptions=[
            "在内存 SQLite (StaticPool) 上单线程串行执行真实服务事务；MySQL InnoDB 多连接行锁等待与死锁检测不在单线程 BFS 覆盖范围内。",
            "金额离散化为 40/60/100 元，覆盖部分核销、分次满额核销与超额拦截边界。",
        ],
        covered_code=[
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.create_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.approve_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.reject_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.ship_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.receive_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.close_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.cancel_return",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.create_claim",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.settle_claim",
            "xing_chen_bio_backend/app/services/purchase_return_service.py:PurchaseReturnService.cancel_claim",
        ],
        invariants=["PRC-1", "PRC-2", "PRC-3", "PRC-4", "PRC-5"],
    )

    _verify_bfs(report)
    _verify_idempotency_and_terminal_guards(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify PurchaseReturnService formal invariants")
    parser.add_argument("--emit-mermaid", type=str, default="")
    args = parser.parse_args(argv)

    rep = run_purchase_return_claim_verification()
    print(rep.format_text())
    if args.emit_mermaid and rep.mermaid_chart:
        out_dir = Path(args.emit_mermaid)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "purchase_return_claim.mmd").write_text(
            rep.mermaid_chart + "\n", encoding="utf-8"
        )
    return 0 if rep.passed else 1


if __name__ == "__main__":
    sys.exit(main())
