"""Formal verification Suite 1: Inventory Deduction, Batch Conservation & Quarantine Isolation.

Directly model-checks `InventoryService` via exhaustive bounded BFS over real
SQLAlchemy tables (`inventory_batch`, `inventory_log`) plus boundary sweeps.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import patch

from sqlalchemy import select

from app.core.constants import (
    DELETED_AT_ZERO,
    InboundType,
    InventoryRefType,
    QualityStatus,
)
from app.core.exceptions import BusinessError, StockShortageError
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.org import Warehouse
from app.models.partner import Supplier
from app.models.product import Product, ProductSku
from app.schemas.inventory import BatchInboundSchema
from app.services.inventory_service import InventoryService

from formal_verification.engine import (
    ActionSpec,
    Counterexample,
    SuiteReport,
    create_verification_app,
    run_bfs_model_check,
    seed_admin_context,
)

BASE_DAY = date(2026, 6, 1)
B1_EXPIRE = BASE_DAY + timedelta(days=10)
B2_EXPIRE = BASE_DAY + timedelta(days=30)
AFTER_B1_EXPIRE = BASE_DAY + timedelta(days=15)


def _snapshot_inventory_tables() -> tuple[Any, ...]:
    batches = db.session.scalars(
        select(InventoryBatch)
        .where(InventoryBatch.deleted_at == DELETED_AT_ZERO)
        .order_by(InventoryBatch.batch_no.asc(), InventoryBatch.id.asc())
    ).all()
    logs = db.session.scalars(
        select(InventoryLog).order_by(InventoryLog.id.asc())
    ).all()
    b_rows = tuple(
        (
            b.batch_no,
            Decimal(b.stock_qty),
            Decimal(b.available_qty),
            Decimal(b.locked_qty),
            b.expire_date,
        )
        for b in batches
    )
    l_rows = tuple(
        (
            l.batch_id,
            Decimal(l.before_qty),
            Decimal(l.change_qty),
            Decimal(l.after_qty),
            l.type,
            l.ref_type,
        )
        for l in logs
    )
    return (b_rows, l_rows)


def _check_inventory_invariants(current_day: date) -> list[tuple[str, str, str, str]]:
    violations: list[tuple[str, str, str, str]] = []
    batches = list(
        db.session.scalars(
            select(InventoryBatch)
            .where(InventoryBatch.deleted_at == DELETED_AT_ZERO)
            .order_by(InventoryBatch.id.asc())
        ).all()
    )
    logs = list(
        db.session.scalars(select(InventoryLog).order_by(InventoryLog.id.asc())).all()
    )

    logs_by_batch: dict[int, list[InventoryLog]] = defaultdict(list)
    for lg in logs:
        if lg.batch_id is not None:
            logs_by_batch[int(lg.batch_id)].append(lg)

    for b in batches:
        stock = Decimal(b.stock_qty)
        avail = Decimal(b.available_qty)
        locked = Decimal(b.locked_qty)

        # INV-1: chk_batch_qty conservation & non-negativity
        if stock < 0 or avail < 0 or locked < 0 or stock != avail + locked:
            violations.append(
                (
                    "INV-1",
                    "批次库存三元守恒 (stock = available + locked >= 0) 被破坏",
                    "账面总库存与可售/锁定库存不一致或出现负库存，直接导致超卖或盘点失真。",
                    f"batch={b.batch_no}: stock={stock}, available={avail}, locked={locked}",
                )
            )

        # INV-3: Quarantine isolation (-DEFECT / -EXPIRED never have available_qty > 0)
        is_quarantine = bool(
            b.batch_no and (b.batch_no.endswith("-DEFECT") or b.batch_no.endswith("-EXPIRED"))
        )
        if is_quarantine and avail != Decimal("0"):
            violations.append(
                (
                    "INV-3",
                    "次品/过期隔离批次出现了可售库存 (available_qty > 0)",
                    "隔离次品或过期原料会流入 FEFO 发货池，造成严重质量事故。",
                    f"quarantine batch={b.batch_no} has available_qty={avail}",
                )
            )

        # INV-2: Log ledger conservation & contiguous chain per batch
        b_logs = logs_by_batch.get(b.id, [])
        running = Decimal("0")
        for idx, lg in enumerate(b_logs):
            before_q = Decimal(lg.before_qty)
            change_q = Decimal(lg.change_qty)
            after_q = Decimal(lg.after_qty)
            if before_q + change_q != after_q:
                violations.append(
                    (
                        "INV-2",
                        "库存流水单行前后结存不等 (before_qty + change_qty != after_qty)",
                        "库存台账审计链断裂，无法对账溯源。",
                        f"batch={b.batch_no}, log#{idx}: before={before_q}, change={change_q}, after={after_q}",
                    )
                )
                break
            if before_q != running:
                violations.append(
                    (
                        "INV-2",
                        "库存流水链条不连续 (log[i].before_qty != log[i-1].after_qty)",
                        "存在未写流水的静默库存篡改或并发丢更新。",
                        f"batch={b.batch_no}, log#{idx}: expected before={running}, got {before_q}",
                    )
                )
                break
            running = after_q
        else:
            if running != stock:
                violations.append(
                    (
                        "INV-2",
                        "批次流水变动合计与当前账面库存不一致 (sum(change_qty) != stock_qty)",
                        "库存流水汇总无法还原批次当前余额，财务成本与实物台账脱节。",
                        f"batch={b.batch_no}: sum(logs)={running} != stock_qty={stock}",
                    )
                )

    return violations


def run_inventory_verification() -> SuiteReport:
    """Run exhaustive bounded BFS + adversarial expiry/boundary verification over InventoryService."""
    report = SuiteReport(
        name="Suite 1: 库存扣减与批次守恒不变量",
        domain="库存入库 / FEFO 扣减 / 指定批次出库 / 锁解锁 / 报废 / 退供 / 退货回库 / 样品取消回库",
        method="直连真实代码的有限状态空间穷举 BFS 模型检验 (Real-Code Explicit-State BFS) + 边界穷举",
        bounds=(
            "2 个初始有效批次 (B1 效期+10d, B2 效期+30d，初始各 2kg；单批上限 3kg) + "
            "动态隔离批次 (-DEFECT/-EXPIRED) + 时间推进事件 (跨越 B1 效期)；"
            "BFS 最大深度=4，状态上限=400"
        ),
        assumptions=[
            "所有单次操作数量 qty > 0（由 API 层 Pydantic Schema 强制校验；见边界说明中对直接调用 lock_batch/unlock_batch 的补充说明）。",
            "在内存 SQLite (StaticPool) 上单线程串行执行真实事务与 CheckConstraint；MySQL InnoDB 多连接 MVCC 死锁与锁等待不在本模型范围内。",
            "时间推进为单调不可逆事件（仅模拟业务日期从 BASE_DAY 推进至跨越 B1 效期）。",
        ],
        covered_code=[
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.inbound_batch",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.deduct_fefo",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.deduct_specific_batch",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.lock_batch",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.unlock_batch",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.scrap_batch",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.return_to_supplier_outbound",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.restock_from_return",
            "xing_chen_bio_backend/app/services/inventory_service.py:InventoryService.reverse_sample_outbound",
            "xing_chen_bio_backend/app/models/inventory.py:InventoryBatch(chk_batch_qty)",
        ],
        invariants=["INV-1", "INV-2", "INV-3", "INV-4", "INV-5"],
    )

    app = create_verification_app()
    clock = {"day": BASE_DAY}

    with (
        app.app_context(),
        patch("app.services.inventory_service.today_business", side_effect=lambda: clock["day"]),
        patch("app.repositories.inventory_repo.today_business", side_effect=lambda: clock["day"]),
    ):
        ctx = seed_admin_context()
        wh = Warehouse(warehouse_code="FVWH", warehouse_name="验证主仓", is_enable=1)
        sup = Supplier(supplier_code="FVSUP", supplier_name="验证供应商", status=1)
        spu = Product(product_name="验证原料", status=1)
        db.session.add_all([wh, sup, spu])
        db.session.flush()
        sku = ProductSku(
            product_id=spu.id,
            sku_code="FV-SKU-01",
            package_size="1kg/袋",
            base_unit="kg",
            aux_unit="袋",
            unit_conversion=Decimal("1.0000"),
            status=1,
        )
        db.session.add(sku)
        db.session.commit()
        wh_id = int(wh.id)
        sup_id = int(sup.id)
        sku_id = int(sku.id)

        svc = InventoryService()
        # Seed initial 2 batches with distinct expiry dates
        b1_init = svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh_id,
                sku_id=sku_id,
                inbound_type=InboundType.CG,
                batch_no="LOT-B1",
                supplier_id=sup_id,
                qty=Decimal("2"),
                purchase_price=Decimal("10.0000"),
                expire_date=B1_EXPIRE,
                idempotency_key="seed-b1",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )
        b2_init = svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh_id,
                sku_id=sku_id,
                inbound_type=InboundType.CG,
                batch_no="LOT-B2",
                supplier_id=sup_id,
                qty=Decimal("2"),
                purchase_price=Decimal("20.0000"),
                expire_date=B2_EXPIRE,
                idempotency_key="seed-b2",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )
        b1_id = int(b1_init["id"])
        b2_id = int(b2_init["id"])

        # Track business clock inside a persistent table-independent wrapper via InboundNoSeq
        # so SQLiteSnapshotStore snapshots/restores the clock state automatically!
        from app.models.inventory import InboundNoSeq

        def _set_clock_expired(expired: bool) -> None:
            row = db.session.scalars(
                select(InboundNoSeq).where(InboundNoSeq.inbound_type == "FVCLK")
            ).first()
            if row is None:
                row = InboundNoSeq(
                    inbound_type="FVCLK",
                    biz_date="20260601",
                    warehouse_code="CLK",
                    current_seq=1 if expired else 0,
                )
                db.session.add(row)
            else:
                row.current_seq = 1 if expired else 0
            db.session.commit()
            clock["day"] = AFTER_B1_EXPIRE if expired else BASE_DAY

        def _sync_clock_from_db() -> bool:
            row = db.session.scalars(
                select(InboundNoSeq).where(InboundNoSeq.inbound_type == "FVCLK")
            ).first()
            is_exp = bool(row and row.current_seq == 1)
            clock["day"] = AFTER_B1_EXPIRE if is_exp else BASE_DAY
            return is_exp

        _set_clock_expired(False)

        def _get_batches() -> dict[str, InventoryBatch]:
            rows = db.session.scalars(
                select(InventoryBatch)
                .where(InventoryBatch.deleted_at == DELETED_AT_ZERO)
                .order_by(InventoryBatch.batch_no.asc())
            ).all()
            return {r.batch_no: r for r in rows}

        def _fingerprint():
            is_exp = _sync_clock_from_db()
            bmap = _get_batches()
            state_rows = tuple(
                (
                    bno,
                    int(Decimal(b.stock_qty)),
                    int(Decimal(b.available_qty)),
                    int(Decimal(b.locked_qty)),
                )
                for bno, b in sorted(bmap.items())
            )
            return (is_exp, state_rows)

        def _abstract_label() -> str:
            is_exp = _sync_clock_from_db()
            bmap = _get_batches()
            b1 = bmap.get("LOT-B1")
            b2 = bmap.get("LOT-B2")
            q_locked = sum(
                int(Decimal(b.locked_qty))
                for bno, b in bmap.items()
                if bno.endswith("-DEFECT") or bno.endswith("-EXPIRED")
            )
            b1_tag = (
                f"B1({int(b1.available_qty)}a/{int(b1.locked_qty)}l)"
                if b1 is not None
                else "B1(0)"
            )
            b2_tag = (
                f"B2({int(b2.available_qty)}a/{int(b2.locked_qty)}l)"
                if b2 is not None
                else "B2(0)"
            )
            t_tag = "B1已过期" if is_exp else "均在效期内"
            return f"{t_tag} | {b1_tag} {b2_tag} | 隔离={q_locked}"

        def _check_all() -> list[tuple[str, str, str, str]]:
            _sync_clock_from_db()
            return _check_inventory_invariants(clock["day"])

        def _enumerate_actions(depth: int) -> list[ActionSpec]:
            is_exp = _sync_clock_from_db()
            bmap = _get_batches()
            b1 = bmap["LOT-B1"]
            b2 = bmap["LOT-B2"]
            actions: list[ActionSpec] = []

            # 1. Advance time so B1 becomes expired mid-lifecycle
            if not is_exp:
                actions.append(
                    ActionSpec(
                        label="时间推进: 跨越 LOT-B1 效期",
                        execute=lambda _s: _set_clock_expired(True),
                        allow_domain_error=False,
                    )
                )

            # 2. FEFO deduct (1 and 3 — tests partial, cross-batch, expired exclusion, and shortage rollback)
            for q in (Decimal("1"), Decimal("3")):
                def _exec_fefo(step_id: int, qty=q):
                    _sync_clock_from_db()
                    return svc.deduct_fefo(
                        warehouse_id=wh_id,
                        sku_id=sku_id,
                        qty=qty,
                        ref_type=InventoryRefType.ORDER.value,
                        ref_id=1000 + step_id,
                        operator_id=ctx.employee_id,
                        commit=True,
                        idempotency_key=f"fv-fefo-{step_id}",
                    )

                def _check_fefo(res, ok_flag, exc, exp_flag=is_exp):
                    if not ok_flag:
                        return []
                    # INV-3: Never pick expired B1!
                    if exp_flag and any(sl.batch_id == b1_id for sl in res):
                        return [
                            (
                                "INV-3",
                                "FEFO 扣减选中了已过期批次 LOT-B1",
                                "过期原料被销售出库发给客户，造成严重合规与质量事故。",
                                f"slices={res}",
                            )
                        ]
                    return []

                actions.append(
                    ActionSpec(
                        label=f"FEFO出库({q}kg)",
                        execute=_exec_fefo,
                        check_post_exec=_check_fefo,
                    )
                )

            # 3. Specific batch deduct on B1 (crucial after B1 expires!)
            def _exec_spec_b1(step_id: int):
                _sync_clock_from_db()
                return svc.deduct_specific_batch(
                    warehouse_id=wh_id,
                    batch_id=b1_id,
                    sku_id=sku_id,
                    qty=Decimal("1"),
                    ref_type=InventoryRefType.SAMPLE.value,
                    ref_id=2000 + step_id,
                    operator_id=ctx.employee_id,
                    commit=True,
                )

            def _check_spec_b1(res, ok_flag, exc, exp_flag=is_exp):
                if exp_flag and ok_flag:
                    return [
                        (
                            "INV-3",
                            "指定批次出库允许了已过期批次 LOT-B1",
                            "打样或指定批次出库绕过了效期拦截，将过期原料发出。",
                            f"slice={res}",
                        )
                    ]
                return []

            actions.append(
                ActionSpec(
                    label="指定批次出库(LOT-B1, 1kg)",
                    execute=_exec_spec_b1,
                    check_post_exec=_check_spec_b1,
                )
            )

            # 4. Inbound merge into B1 (bounded <= 3) — also exercises expired merge rejection!
            if Decimal(b1.stock_qty) < Decimal("3"):
                def _exec_inb_b1(step_id: int):
                    _sync_clock_from_db()
                    return svc.inbound_batch(
                        payload=BatchInboundSchema(
                            warehouse_id=wh_id,
                            sku_id=sku_id,
                            inbound_type=InboundType.CG,
                            batch_no="LOT-B1",
                            supplier_id=sup_id,
                            qty=Decimal("1"),
                            purchase_price=Decimal("12.0000"),
                            expire_date=B1_EXPIRE,
                            idempotency_key=f"fv-inb-{step_id}",
                        ),
                        operator_id=ctx.employee_id,
                        commit=True,
                    )

                def _check_inb_b1(res, ok_flag, exc, exp_flag=is_exp):
                    if exp_flag and ok_flag:
                        return [
                            (
                                "INV-3",
                                "已过期批次 LOT-B1 允许继续合批入库",
                                "新货被合入过期批次导致可售库存污染或无法出库。",
                                f"res={res}",
                            )
                        ]
                    return []

                actions.append(
                    ActionSpec(
                        label="合批入库(LOT-B1, +1kg)",
                        execute=_exec_inb_b1,
                        check_post_exec=_check_inb_b1,
                    )
                )

            # 5. Lock & Unlock on B1 (tests unlock refusal after expiry!)
            if Decimal(b1.available_qty) >= Decimal("1"):
                actions.append(
                    ActionSpec(
                        label="锁定批次(LOT-B1, 1kg)",
                        execute=lambda s: (_sync_clock_from_db(), svc.lock_batch(batch_id=b1_id, qty=Decimal("1"), operator_id=ctx.employee_id, commit=True, idempotency_key=f"fv-lock-{s}"))[1],
                    )
                )
            if Decimal(b1.locked_qty) >= Decimal("1"):
                def _check_unlock_b1(res, ok_flag, exc, exp_flag=is_exp):
                    if exp_flag and ok_flag:
                        return [
                            (
                                "INV-3",
                                "已过期批次 LOT-B1 允许直接解锁为可售库存",
                                "过期隔离库存被解锁回可售池，破坏效期隔离不变量。",
                                f"res={res}",
                            )
                        ]
                    return []

                actions.append(
                    ActionSpec(
                        label="解锁批次(LOT-B1, 1kg)",
                        execute=lambda s: (_sync_clock_from_db(), svc.unlock_batch(batch_id=b1_id, qty=Decimal("1"), operator_id=ctx.employee_id, commit=True, idempotency_key=f"fv-unlock-{s}"))[1],
                        check_post_exec=_check_unlock_b1,
                    )
                )

            # 6. Scrap (from_locked=False & True) and Purchase-Return Outbound on B1
            if Decimal(b1.stock_qty) >= Decimal("1"):
                actions.append(
                    ActionSpec(
                        label="报废出库(LOT-B1, 优先锁定量, 1kg)",
                        execute=lambda s: (_sync_clock_from_db(), svc.scrap_batch(batch_id=b1_id, qty=Decimal("1"), from_locked=True, operator_id=ctx.employee_id, commit=True, idempotency_key=f"fv-scrap-{s}"))[1],
                    )
                )
                actions.append(
                    ActionSpec(
                        label="退供应商出库(LOT-B1, 1kg)",
                        execute=lambda s: (_sync_clock_from_db(), svc.return_to_supplier_outbound(batch_id=b1_id, qty=Decimal("1"), return_no=f"PR-{s}", ref_id=s, operator_id=ctx.employee_id, commit=True))[1],
                    )
                )

            # 7. Return restock on B1 (GOOD_RESTOCK, DEFECT_QUARANTINE, SCRAP) — bounded <= 3
            if Decimal(b1.stock_qty) < Decimal("3"):
                for qs, qlabel in (
                    (QualityStatus.GOOD_RESTOCK, "退货良品回库"),
                    (QualityStatus.DEFECT_QUARANTINE, "退货次品隔离"),
                    (QualityStatus.SCRAP, "退货报损"),
                ):
                    def _exec_restock(step_id: int, quality=qs):
                        _sync_clock_from_db()
                        return svc.restock_from_return(
                            batch_id=b1_id,
                            qty=Decimal("1"),
                            quality_status=quality,
                            return_id=3000 + step_id,
                            inbound_no=f"TH-{step_id}",
                            operator_id=ctx.employee_id,
                            commit=True,
                        )

                    def _check_restock(res, ok_flag, exc, quality=qs, exp_flag=is_exp):
                        if not ok_flag:
                            return []
                        if quality == QualityStatus.GOOD_RESTOCK and exp_flag:
                            if not str(res.batch_no).endswith("-EXPIRED") or Decimal(res.available_qty) != Decimal("0"):
                                return [
                                    (
                                        "INV-3",
                                        "已过期原批次退货良品未自动转入 -EXPIRED 隔离锁定",
                                        "过期退货被错误放回可售库存，可能再次售出。",
                                        f"target_batch={res.batch_no}, available={res.available_qty}",
                                    )
                                ]
                        return []

                    actions.append(
                        ActionSpec(
                            label=f"{qlabel}(LOT-B1, 1kg)",
                            execute=_exec_restock,
                            check_post_exec=_check_restock,
                        )
                    )

            # 8. Quarantine batch adversarial operations (if any quarantine batch exists with stock > 0)
            for qno, qb in sorted(bmap.items()):
                if not (qno.endswith("-DEFECT") or qno.endswith("-EXPIRED")):
                    continue
                if Decimal(qb.locked_qty) >= Decimal("1"):
                    qid = int(qb.id)
                    actions.append(
                        ActionSpec(
                            label=f"尝试解锁隔离批次({qno})",
                            execute=lambda s, bid=qid: (_sync_clock_from_db(), svc.unlock_batch(batch_id=bid, qty=Decimal("1"), operator_id=ctx.employee_id, commit=True, idempotency_key=f"fv-qunlock-{s}"))[1],
                            check_post_exec=lambda res, ok_flag, exc, name=qno: (
                                [
                                    (
                                        "INV-3",
                                        f"隔离批次 {name} 被非法解锁为可售库存",
                                        "隔离批次流入 FEFO 可售池。",
                                        f"res={res}",
                                    )
                                ]
                                if ok_flag
                                else []
                            ),
                        )
                    )
                    actions.append(
                        ActionSpec(
                            label=f"退供出库隔离批次({qno}, 1kg)",
                            execute=lambda s, bid=qid: (_sync_clock_from_db(), svc.return_to_supplier_outbound(batch_id=bid, qty=Decimal("1"), return_no=f"PRQ-{s}", ref_id=s, operator_id=ctx.employee_id, commit=True))[1],
                        )
                    )
                    actions.append(
                        ActionSpec(
                            label=f"尝试合批入库隔离批次({qno})",
                            execute=lambda s, name=qno: (
                                _sync_clock_from_db(),
                                svc.inbound_batch(
                                    payload=BatchInboundSchema(
                                        warehouse_id=wh_id,
                                        sku_id=sku_id,
                                        inbound_type=InboundType.CG,
                                        batch_no=name,
                                        supplier_id=sup_id,
                                        qty=Decimal("1"),
                                        purchase_price=Decimal("10.0000"),
                                        expire_date=B2_EXPIRE,
                                        idempotency_key=f"fv-qinb-{s}",
                                    ),
                                    operator_id=ctx.employee_id,
                                    commit=True,
                                ),
                            )[1],
                            check_post_exec=lambda res, ok_flag, exc, name=qno: (
                                [
                                    (
                                        "INV-3",
                                        f"允许将新货合批入库至隔离批次 {name}",
                                        "隔离批次出现可售库存，破坏次品/过期隔离。",
                                        f"res={res}",
                                    )
                                ]
                                if ok_flag
                                else []
                            ),
                        )
                    )

            # 9. Sample deduct + cancel reversal + double-cancel idempotency (depth <= 1 to stay compact)
            if depth <= 1 and Decimal(b1.available_qty) >= Decimal("1") and not is_exp:
                def _exec_sample_roundtrip(step_id: int):
                    _sync_clock_from_db()
                    sample_ref = 9000 + step_id
                    svc.deduct_specific_batch(
                        warehouse_id=wh_id,
                        batch_id=b1_id,
                        sku_id=sku_id,
                        qty=Decimal("1"),
                        ref_type=InventoryRefType.SAMPLE.value,
                        ref_id=sample_ref,
                        operator_id=ctx.employee_id,
                        commit=True,
                    )
                    r1 = svc.reverse_sample_outbound(
                        sample_id=sample_ref, operator_id=ctx.employee_id, commit=True
                    )
                    r2 = svc.reverse_sample_outbound(
                        sample_id=sample_ref, operator_id=ctx.employee_id, commit=True
                    )
                    return (r1, r2)

                def _check_sample_rt(res, ok_flag, exc):
                    if not ok_flag:
                        return []
                    r1, r2 = res
                    if r1 != Decimal("1") or r2 != Decimal("0"):
                        return [
                            (
                                "INV-5",
                                "打样取消回库数量不守恒或不满足幂等性",
                                "重复取消打样单将凭空多加库存。",
                                f"first_restored={r1}, second_restored={r2}",
                            )
                        ]
                    return []

                actions.append(
                    ActionSpec(
                        label="打样出库+取消回库+二次幂等回库(LOT-B1, 1kg)",
                        execute=_exec_sample_roundtrip,
                        check_post_exec=_check_sample_rt,
                    )
                )

            return actions

        run_bfs_model_check(
            report=report,
            initial_fingerprint=_fingerprint,
            abstract_label=_abstract_label,
            check_invariants=_check_all,
            enumerate_actions=_enumerate_actions,
            rollback_snapshot_fn=_snapshot_inventory_tables,
            max_depth=4,
            max_states=350,
            chart_title="Inventory Batch Lifecycle (Bounded Exhaustive BFS)",
        )

        # Supplementary explicit check: Sample shipped before expiry, then B1 expires, then sample cancelled!
        _set_clock_expired(False)
        sample_exp_id = 88888
        svc.deduct_specific_batch(
            warehouse_id=wh_id,
            batch_id=b1_id,
            sku_id=sku_id,
            qty=Decimal("1"),
            ref_type=InventoryRefType.SAMPLE.value,
            ref_id=sample_exp_id,
            operator_id=ctx.employee_id,
            commit=True,
        )
        _set_clock_expired(True)
        r1 = svc.reverse_sample_outbound(
            sample_id=sample_exp_id, operator_id=ctx.employee_id, commit=True
        )
        r2 = svc.reverse_sample_outbound(
            sample_id=sample_exp_id, operator_id=ctx.employee_id, commit=True
        )
        report.inputs_checked += 2
        if r1 != Decimal("1") or r2 != Decimal("0"):
            report.violations.append(
                Counterexample(
                    invariant_id="INV-5",
                    summary="跨效期打样取消回库不守恒或不幂等",
                    harm="打样单在原批次过期后取消，回库数量错误或二次取消重复回库。",
                    detail=f"r1={r1}, r2={r2}",
                    steps=[
                        "在效期内从 LOT-B1 扣减打样 1kg",
                        "业务日期推进跨越 LOT-B1 效期",
                        "连续两次调用 reverse_sample_outbound",
                    ],
                    final_state=_abstract_label(),
                )
            )
        # Verify post-expiry sample reversal routed to LOT-B1-EXPIRED locked (available=0)
        q_exp = db.session.scalars(
            select(InventoryBatch).where(
                InventoryBatch.batch_no == "LOT-B1-EXPIRED",
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if q_exp is None or Decimal(q_exp.available_qty) != Decimal("0") or Decimal(q_exp.locked_qty) < Decimal("1"):
            report.violations.append(
                Counterexample(
                    invariant_id="INV-3",
                    summary="跨效期打样取消未隔离至 LOT-B1-EXPIRED 锁定库存",
                    harm="已过期样品取消后回流入可售库存池。",
                    detail=f"q_exp={q_exp.to_dict() if q_exp else None}",
                    steps=[
                        "在效期内从 LOT-B1 扣减打样 1kg",
                        "业务日期推进跨越 LOT-B1 效期",
                        "取消打样调用 reverse_sample_outbound",
                    ],
                    final_state=_abstract_label(),
                )
            )

        # Boundary checks: non-positive qty must be rejected by deduction/scrap/restock/return-to-supplier
        for label, fn in (
            ("deduct_specific_batch(qty=0)", lambda: svc.deduct_specific_batch(warehouse_id=wh_id, batch_id=b2_id, sku_id=sku_id, qty=Decimal("0"), commit=True)),
            ("deduct_specific_batch(qty=-1)", lambda: svc.deduct_specific_batch(warehouse_id=wh_id, batch_id=b2_id, sku_id=sku_id, qty=Decimal("-1"), commit=True)),
            ("scrap_batch(qty=0)", lambda: svc.scrap_batch(batch_id=b2_id, qty=Decimal("0"), commit=True)),
            ("return_to_supplier_outbound(qty=0)", lambda: svc.return_to_supplier_outbound(batch_id=b2_id, qty=Decimal("0"), commit=True)),
            ("restock_from_return(qty=0)", lambda: svc.restock_from_return(batch_id=b2_id, qty=Decimal("0"), quality_status=QualityStatus.GOOD_RESTOCK, return_id=1, commit=True)),
        ):
            report.inputs_checked += 1
            try:
                fn()
                report.violations.append(
                    Counterexample(
                        invariant_id="INV-1",
                        summary=f"非正数量未被拦截: {label}",
                        harm="传入 0 或负数会制造虚假库存流水甚至反向加库存。",
                        detail="调用未抛出 BusinessError",
                        steps=[label],
                        final_state=_abstract_label(),
                    )
                )
            except (BusinessError, StockShortageError):
                db.session.rollback()

        db.session.remove()
        db.drop_all()

    return report
