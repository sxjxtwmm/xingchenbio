"""Formal verification Suite 3: Refund State Machine, Return Closure & Monthly Statement Conservation.

Directly model-checks `FinanceService` and `OrderService` via exhaustive bounded BFS
over real SQLAlchemy tables (`order_info`, `order_payment`, `refund`, `sales_return_note`,
`monthly_statement`).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import func, select

from app.core.constants import (
    CREDIT_MEMO_METHOD,
    DELETED_AT_ZERO,
    DeliveryType,
    InboundType,
    LogisticsCompany,
    OrderChannel,
    OrderPayStatus,
    OrderStatus,
    PaymentRecordStatus,
    QualityStatus,
    RefundKind,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SettlementType,
    StatementStatus,
)
from app.extensions import db
from app.models.finance import MonthlyStatement, OrderPayment, Refund
from app.models.fulfillment import DeliveryNote, SalesReturnItem, SalesReturnNote
from app.models.order import OrderInfo
from app.models.org import LegalEntity, Shop, Warehouse
from app.models.partner import Customer, Supplier
from app.models.product import Product, ProductSku
from app.schemas.inventory import BatchInboundSchema
from app.schemas.order import (
    DeliveryCreateSchema,
    MonthlyStatementGenerateSchema,
    MonthlyStatementSettleSchema,
    OrderCreateSchema,
    OrderItemInput,
    PaymentCreateSchema,
    ReceivableAdjustmentSchema,
    RefundCreateSchema,
    SalesReturnCreateSchema,
    SalesReturnItemInput,
    SalesReturnStatusUpdateSchema,
)
from app.services.finance_service import FinanceService
from app.services.inventory_service import InventoryService
from app.services.order_service import OrderService

from formal_verification.engine import (
    ActionSpec,
    SuiteReport,
    create_verification_app,
    run_bfs_model_check,
    seed_admin_context,
)

BASE_DAY = date(2026, 6, 10)
PERIOD = "2026-06"


def _compute_order_ledger(order_id: int) -> dict[str, Decimal | int | str | None]:
    order = db.session.get(OrderInfo, order_id)
    paid = Decimal(
        db.session.scalar(
            select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                OrderPayment.order_id == order_id,
                OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
            )
        )
        or Decimal("0.00")
    )
    refunds = list(
        db.session.scalars(
            select(Refund).where(Refund.order_id == order_id).order_by(Refund.id.asc())
        ).all()
    )
    cash_ref = Decimal("0.00")
    cm_total = Decimal("0.00")
    for r in refunds:
        if r.status != RefundStatus.SUCCESS.value:
            continue
        if (r.refund_method or "").strip().lower() == CREDIT_MEMO_METHOD:
            cm_total += Decimal(r.refund_amount)
        else:
            cash_ref += Decimal(r.refund_amount)
    pay_amount = Decimal(order.pay_amount or Decimal("0.00"))
    net_cash = paid - cash_ref
    receivable = pay_amount - cash_ref - cm_total
    return {
        "order": order,
        "pay_amount": pay_amount,
        "cash_paid": paid,
        "cash_refunded": cash_ref,
        "credit_memo_total": cm_total,
        "net_cash_paid": net_cash,
        "receivable": receivable,
        "refunds": refunds,
    }


def _check_financial_invariants(order_id: int, return_id: int | None = None) -> list[tuple[str, str, str, str]]:
    errs: list[tuple[str, str, str, str]] = []
    m = _compute_order_ledger(order_id)
    order: OrderInfo = m["order"]
    pay_amount: Decimal = m["pay_amount"]
    cash_paid: Decimal = m["cash_paid"]
    cash_ref: Decimal = m["cash_refunded"]
    cm_total: Decimal = m["credit_memo_total"]
    net_cash: Decimal = m["net_cash_paid"]
    receivable: Decimal = m["receivable"]
    refunds: list[Refund] = m["refunds"]

    # REF-1: Refund row structural invariants
    for r in refunds:
        if r.status == RefundStatus.PENDING.value and r.refund_time is not None:
            errs.append(
                (
                    "REF-1",
                    "PENDING 待审退款提前写入了实际退款时间 refund_time",
                    "待审批单据被报表或资金流水误计为已出账。",
                    f"refund_no={r.refund_no}, status={r.status}, refund_time={r.refund_time}",
                )
            )
        if r.status == RefundStatus.SUCCESS.value and r.refund_time is None:
            errs.append(
                (
                    "REF-1",
                    "SUCCESS 已入账退款缺少 refund_time",
                    "财务退款报表按 refund_time 统计时将漏计该笔退款。",
                    f"refund_no={r.refund_no}, status={r.status}, refund_time=None",
                )
            )
        if r.status == RefundStatus.REJECTED.value and r.third_party_no is not None:
            errs.append(
                (
                    "REF-1",
                    "REJECTED 驳回退款未释放第三方流水号 third_party_no",
                    "财务修正后使用原外部退款流水号重提时被唯一索引永久锁死。",
                    f"refund_no={r.refund_no}, third_party_no={r.third_party_no}",
                )
            )

    # REF-3: Cash & payable caps
    if cash_ref < 0 or cash_ref > cash_paid:
        errs.append(
            (
                "REF-3",
                "累计现金退款超过订单实收现金 (cash_refunded > cash_paid)",
                "向客户退出了超出实收金额的现金，造成直接资金损失。",
                f"cash_refunded={cash_ref} > cash_paid={cash_paid}",
            )
        )
    if cash_ref + cm_total > pay_amount:
        errs.append(
            (
                "REF-3",
                "累计现金退款 + 应收贷项冲减超过订单应付总额",
                "同一订单同时发生重复退款与贷项冲减，导致应收为负、毛利失真。",
                f"cash_ref={cash_ref} + cm={cm_total} > pay_amount={pay_amount}",
            )
        )
    if net_cash > max(receivable, Decimal("0.00")):
        errs.append(
            (
                "REF-3",
                "客户净实收超过订单当前净应收 (net_cash_paid > receivable)",
                "存在超收货款或已收现金部分被误挂应收贷项冲减而非现金退款。",
                f"net_cash={net_cash} > receivable={receivable} (paid={cash_paid}, cash_ref={cash_ref}, cm={cm_total})",
            )
        )

    # REF-5: Order pay_status consistency
    if pay_amount > Decimal("0.00"):
        rec_clamped = max(receivable, Decimal("0.00"))
        if net_cash <= Decimal("0.00"):
            expected_ps = OrderPayStatus.UNPAID.value
        elif net_cash >= rec_clamped:
            expected_ps = OrderPayStatus.PAID.value
        else:
            expected_ps = OrderPayStatus.UNPAID.value
        if int(order.pay_status or 0) != int(expected_ps):
            errs.append(
                (
                    "REF-5",
                    "订单付款状态 (pay_status) 与实时实收/应收台账不一致",
                    "已结清订单长期挂未付或已全额退款订单仍显示已付，误导业务与催收。",
                    f"pay_status={order.pay_status}, expected={expected_ps} "
                    f"(net_cash={net_cash}, receivable={rec_clamped}, paid={cash_paid}, cash_ref={cash_ref}, cm={cm_total})",
                )
            )

    # REF-4: Return note ceiling & physical-return closure
    if return_id is not None:
        sr_note = db.session.get(SalesReturnNote, return_id)
        if sr_note is not None:
            refundable = FinanceService._return_note_refundable(return_id=return_id)
            ret_success = sum(
                (
                    Decimal(r.refund_amount)
                    for r in refunds
                    if r.return_id == return_id and r.status == RefundStatus.SUCCESS.value
                ),
                Decimal("0.00"),
            )
            if ret_success > refundable:
                errs.append(
                    (
                        "REF-4",
                        "退货单累计成功退款超过退货单可退上限",
                        "同一张退货单被重复或超额退款。",
                        f"return_refunded={ret_success} > refundable={refundable}",
                    )
                )
            sr_items = list(
                db.session.scalars(
                    select(SalesReturnItem).where(SalesReturnItem.return_id == return_id)
                ).all()
            )
            has_physical = any(
                int(it.return_type or 0) == int(ReturnType.RETURN_AND_REFUND)
                for it in sr_items
            )
            any_stored_qty = any(Decimal(it.actual_qty or 0) > 0 for it in sr_items)
            if sr_note.status == ReturnStatus.REFUNDED.value and has_physical and not any_stored_qty:
                errs.append(
                    (
                        "REF-4",
                        "实物退货单未经过质检入库 (STORED) 即被关闭为 REFUNDED",
                        "跳过仓库质检入库直接关闭退货单，导致退回货物永远不会回补库存。",
                        f"return_no={sr_note.return_no}, status={sr_note.status}, actual_qtys={[it.actual_qty for it in sr_items]}",
                    )
                )
            if sr_note.status == ReturnStatus.REJECTED.value:
                active_ref = [
                    r
                    for r in refunds
                    if r.return_id == return_id
                    and r.status in (RefundStatus.PENDING.value, RefundStatus.PROCESSING.value, RefundStatus.SUCCESS.value)
                ]
                if active_ref:
                    errs.append(
                        (
                            "REF-4",
                            "已驳回退货单上仍存在未驳回/已成功的关联退款",
                            "退货单已作废但退款记录仍然有效，造成资金与售后状态撕裂。",
                            f"active_refunds={[(r.refund_no, r.status, r.refund_amount) for r in active_ref]}",
                        )
                    )

    # REF-7: Cancelled order cleanliness
    if order.order_status == OrderStatus.CANCELLED.value:
        if net_cash > Decimal("0.00"):
            errs.append(
                (
                    "REF-7",
                    "已取消订单仍持有大于 0 的净实收现金",
                    "客户货款挂在已作废订单上，应收预收与现金流永久失真。",
                    f"cancelled order has net_cash={net_cash}",
                )
            )
        pending_refs = [
            r
            for r in refunds
            if r.status in (RefundStatus.PENDING.value, RefundStatus.PROCESSING.value)
        ]
        if pending_refs:
            errs.append(
                (
                    "REF-7",
                    "已取消订单仍存在 PENDING/PROCESSING 退款或调整单",
                    "作废后继续审批该退款会向已取消订单出账。",
                    f"pending_refs={[(r.refund_no, r.status) for r in pending_refs]}",
                )
            )
        deliv_cnt = db.session.scalar(
            select(func.count(DeliveryNote.id)).where(
                DeliveryNote.order_id == order_id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        )
        if deliv_cnt:
            errs.append(
                (
                    "REF-7",
                    "已发货订单被直接取消",
                    "库存已扣减但订单作废，货款两空。",
                    f"delivery_count={deliv_cnt}",
                )
            )
        if order.statement_id is not None:
            st = db.session.get(MonthlyStatement, int(order.statement_id))
            if st is not None and st.deleted_at == DELETED_AT_ZERO:
                errs.append(
                    (
                        "REF-7",
                        "已取消订单仍挂载在有效月结对账单上",
                        "作废订单仍向客户对账催收。",
                        f"statement_id={st.id}, status={st.status}",
                    )
                )

    return errs


def _verify_refund_approval_bfs(report: SuiteReport) -> None:
    """Part 3A: Exhaustive BFS over refund approval state machine, adjustments & return closure."""
    app = create_verification_app()
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("50.00")

    with (
        app.app_context(),
        patch("app.services.inventory_service.today_business", return_value=BASE_DAY),
        patch("app.repositories.inventory_repo.today_business", return_value=BASE_DAY),
        patch("app.services.finance_service.today_cn", return_value=BASE_DAY),
    ):
        ctx = seed_admin_context()
        ent = LegalEntity(entity_name="财务验证主体")
        wh = Warehouse(warehouse_code="FINW", warehouse_name="财务验证仓", is_enable=1)
        sup = Supplier(supplier_code="FINSUP", supplier_name="财务验证供应商", status=1)
        spu = Product(product_name="财务验证原料", status=1)
        db.session.add_all([ent, wh, sup, spu])
        db.session.flush()
        shop = Shop(entity_id=ent.id, shop_name="财务验证店铺", platform="OFFLINE")
        cust = Customer(
            customer_type=2,
            customer_name="月结验证客户",
            settlement_type=SettlementType.MONTHLY.value,
            monthly_due_day=15,
            credit_limit=Decimal("10000.00"),
        )
        sku = ProductSku(
            product_id=spu.id,
            sku_code="FIN-SKU-01",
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
        fin_svc = FinanceService()

        inv_svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh_id,
                sku_id=sku_id,
                inbound_type=InboundType.CG,
                batch_no="FIN-B1",
                supplier_id=sup_id,
                qty=Decimal("10"),
                purchase_price=Decimal("20.0000"),
                expire_date=BASE_DAY + timedelta(days=90),
                idempotency_key="fin-b1",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )

        # Shipped MONTHLY order (pay_amount = 100.00) + 1 physical return note in APPLY worth 50.00
        ord_data = ord_svc.create_order(
            payload=OrderCreateSchema(
                shop_id=shop_id,
                order_channel=OrderChannel.OFFLINE,
                customer_id=cust_id,
                paid=False,
                items=[
                    OrderItemInput(
                        sku_id=sku_id,
                        quantity=Decimal("2"),
                        unit="kg",
                        unit_price=Decimal("50.00"),
                    )
                ],
            ),
            ctx=ctx,
        )
        order_id = int(ord_data["id"])
        oi_id = int(ord_data["items"][0]["id"])
        ord_svc.ship_order(
            payload=DeliveryCreateSchema(
                order_id=order_id,
                warehouse_id=wh_id,
                delivery_type=DeliveryType.SELF,
                logistics_company=LogisticsCompany.SF,
                shipping_cost=Decimal("0.00"),
                idempotency_key="fin-ship-1",
            ),
            operator_id=ctx.employee_id,
            ctx=ctx,
        )
        ret_data = ord_svc.create_sales_return(
            payload=SalesReturnCreateSchema(
                order_id=order_id,
                warehouse_id=wh_id,
                auto_store=False,
                items=[
                    SalesReturnItemInput(
                        order_item_id=oi_id,
                        return_qty=Decimal("1"),
                        return_type=ReturnType.RETURN_AND_REFUND,
                        quality_status=QualityStatus.GOOD_RESTOCK,
                    )
                ],
            ),
            operator_id=ctx.employee_id,
            ctx=ctx,
        )
        return_id = int(ret_data["id"])

        def _state_snapshot():
            m = _compute_order_ledger(order_id)
            sr = db.session.get(SalesReturnNote, return_id)
            ref_tuples = tuple(
                (
                    r.status,
                    r.refund_method == CREDIT_MEMO_METHOD,
                    r.return_id is not None,
                    int(Decimal(r.refund_amount)),
                )
                for r in m["refunds"]
            )
            return (
                int(m["order"].pay_status or 0),
                int(m["cash_paid"]),
                int(m["cash_refunded"]),
                int(m["credit_memo_total"]),
                sr.status if sr else "",
                tuple(sorted(ref_tuples)),
            )

        def _abstract_label() -> str:
            m = _compute_order_ledger(order_id)
            sr = db.session.get(SalesReturnNote, return_id)
            pending_n = sum(1 for r in m["refunds"] if r.status == RefundStatus.PENDING.value)
            succ_n = sum(1 for r in m["refunds"] if r.status == RefundStatus.SUCCESS.value)
            rej_n = sum(1 for r in m["refunds"] if r.status == RefundStatus.REJECTED.value)
            ps = "PAID" if int(m["order"].pay_status or 0) == 1 else "UNPAID"
            return f"{ps} | 净收={int(m['net_cash_paid'])} 应收={int(m['receivable'])} | 退货={sr.status} | 退单(P{pending_n}/S{succ_n}/R{rej_n})"

        def _actions(depth: int) -> list[ActionSpec]:
            m = _compute_order_ledger(order_id)
            sr = db.session.get(SalesReturnNote, return_id)
            refunds: list[Refund] = m["refunds"]
            acts: list[ActionSpec] = []

            # 1. Payments (50 or 100)
            if m["cash_paid"] < Decimal("100"):
                for amt in (Decimal("50.00"), Decimal("100.00")):
                    acts.append(
                        ActionSpec(
                            label=f"登记收款({int(amt)}元)",
                            execute=lambda s, a=amt: fin_svc.record_payment(
                                payload=PaymentCreateSchema(
                                    order_id=order_id,
                                    pay_amount=a,
                                    pay_method="BANK",
                                    idempotency_key=f"fv-pay-{s}",
                                ),
                                ctx=ctx,
                            ),
                        )
                    )

            # 2. Create refunds / receivable adjustments (bounded to max 2 non-auto refund rows)
            if len(refunds) < 2:
                # 2a. Small cash refund (30 < threshold 50 -> immediate SUCCESS)
                acts.append(
                    ActionSpec(
                        label="登记小额直接现金退款(30元→直通)",
                        execute=lambda s: fin_svc.record_refund(
                            payload=RefundCreateSchema(
                                order_id=order_id,
                                refund_amount=Decimal("30.00"),
                                refund_method="BANK",
                                refund_kind=RefundKind.COMPENSATION,
                                idempotency_key=f"fv-ref30-{s}",
                            ),
                            ctx=ctx,
                        ),
                    )
                )
                # 2b. Large return-linked cash refund (50 >= threshold 50 -> PENDING)
                def _pre_pending_check():
                    mm = _compute_order_ledger(order_id)
                    ssr = db.session.get(SalesReturnNote, return_id)
                    return (
                        int(mm["order"].pay_status or 0),
                        mm["cash_refunded"],
                        mm["credit_memo_total"],
                        ssr.status if ssr else "",
                    )

                pre_sig = _pre_pending_check()

                def _check_pending_zero_side_effects(res, ok_flag, exc, expected_pre=pre_sig):
                    if not ok_flag:
                        return []
                    if res["status"] != RefundStatus.PENDING.value:
                        return [
                            (
                                "REF-1",
                                "达到审批阈值的大额退款未进入 PENDING 状态",
                                "大额退款绕过 finance:approve 审批直接出账。",
                                f"amount={res['refund_amount']}, got status={res['status']}",
                            )
                        ]
                    post_sig = _pre_pending_check()
                    if post_sig != expected_pre:
                        return [
                            (
                                "REF-2",
                                "PENDING 待审退款提前产生了资金或状态副作用",
                                "尚未审批通过的退款提前改写了订单付款状态、退货状态或累计退款额。",
                                f"before={expected_pre} != after={post_sig}",
                            )
                        ]
                    return []

                acts.append(
                    ActionSpec(
                        label="申请关联退货单大额现金退款(50元→PENDING)",
                        execute=lambda s: fin_svc.record_refund(
                            payload=RefundCreateSchema(
                                order_id=order_id,
                                return_id=return_id,
                                refund_amount=Decimal("50.00"),
                                refund_method="BANK",
                                third_party_no=f"TP-REF-{s}",
                                idempotency_key=f"fv-ref50-{s}",
                            ),
                            ctx=ctx,
                        ),
                        check_post_exec=_check_pending_zero_side_effects,
                    )
                )
                # 2c. Large receivable adjustment (50 >= threshold 50 -> PENDING credit_memo)
                acts.append(
                    ActionSpec(
                        label="申请大额应收坏账调整(50元→PENDING)",
                        execute=lambda s: fin_svc.record_receivable_adjustment(
                            payload=ReceivableAdjustmentSchema(
                                order_id=order_id,
                                amount=Decimal("50.00"),
                                adjust_kind=RefundKind.BAD_DEBT,
                                reason="形式化验证坏账核销",
                                idempotency_key=f"fv-adj50-{s}",
                            ),
                            ctx=ctx,
                        ),
                        check_post_exec=_check_pending_zero_side_effects,
                    )
                )
                # 2d. Small receivable adjustment (30 < threshold 50 -> immediate SUCCESS credit_memo)
                acts.append(
                    ActionSpec(
                        label="登记小额应收折让调整(30元→直通)",
                        execute=lambda s: fin_svc.record_receivable_adjustment(
                            payload=ReceivableAdjustmentSchema(
                                order_id=order_id,
                                amount=Decimal("30.00"),
                                adjust_kind=RefundKind.PRICE_DIFF,
                                reason="形式化验证价格折让",
                                idempotency_key=f"fv-adj30-{s}",
                            ),
                            ctx=ctx,
                        ),
                    )
                )

            # 3. Approve / Reject every existing refund (including terminal-state illegal transitions!)
            for idx, r in enumerate(refunds):
                rid = int(r.id)
                r_status = r.status
                r_amt = Decimal(r.refund_amount)

                def _check_approve(res, ok_flag, exc, prev_st=r_status):
                    if prev_st == RefundStatus.REJECTED.value and ok_flag:
                        return [
                            (
                                "REF-1",
                                "已驳回 (REJECTED) 的退款单被非法审批通过",
                                "已驳回退款单死灰复燃重复出账。",
                                f"refund transitioned REJECTED -> {res.get('status')}",
                            )
                        ]
                    if prev_st == RefundStatus.SUCCESS.value and not ok_flag:
                        return [
                            (
                                "REF-1",
                                "已成功 (SUCCESS) 的退款单重复审批未保持幂等",
                                "重试审批接口返回异常而非幂等结果。",
                                f"exc={exc}",
                            )
                        ]
                    return []

                def _check_reject(res, ok_flag, exc, prev_st=r_status):
                    if prev_st == RefundStatus.SUCCESS.value and ok_flag:
                        return [
                            (
                                "REF-1",
                                "已成功 (SUCCESS) 的退款单被非法驳回",
                                "已出账退款被回退为 REJECTED，资金与账面脱节。",
                                f"refund transitioned SUCCESS -> {res.get('status')}",
                            )
                        ]
                    if prev_st == RefundStatus.REJECTED.value and not ok_flag:
                        return [
                            (
                                "REF-1",
                                "已驳回 (REJECTED) 的退款单重复驳回未保持幂等",
                                "重试驳回接口返回异常而非幂等结果。",
                                f"exc={exc}",
                            )
                        ]
                    return []

                acts.append(
                    ActionSpec(
                        label=f"审批通过退款#{idx+1}({r_status},{int(r_amt)}元)",
                        execute=lambda s, target_id=rid: fin_svc.approve_refund(
                            refund_id=target_id, ctx=ctx, remark="验证通过"
                        ),
                        check_post_exec=_check_approve,
                    )
                )
                acts.append(
                    ActionSpec(
                        label=f"驳回退款#{idx+1}({r_status},{int(r_amt)}元)",
                        execute=lambda s, target_id=rid: fin_svc.reject_refund(
                            refund_id=target_id, ctx=ctx, reason="验证驳回"
                        ),
                        check_post_exec=_check_reject,
                    )
                )

            # 4. Return status transitions
            if sr.status == ReturnStatus.APPLY.value:
                acts.append(
                    ActionSpec(
                        label="退货质检入库(APPLY→STORED,触发月结自动贷项)",
                        execute=lambda s: ord_svc.update_return_status(
                            return_id=return_id,
                            payload=SalesReturnStatusUpdateSchema(status=ReturnStatus.STORED),
                            ctx=ctx,
                        ),
                    )
                )
                acts.append(
                    ActionSpec(
                        label="驳回退货单(APPLY→REJECTED)",
                        execute=lambda s: ord_svc.update_return_status(
                            return_id=return_id,
                            payload=SalesReturnStatusUpdateSchema(status=ReturnStatus.REJECTED),
                            ctx=ctx,
                        ),
                    )
                )
                # Adversarial: try jumping straight APPLY -> REFUNDED on a physical return!
                acts.append(
                    ActionSpec(
                        label="尝试跳过入库关闭实物退货单(APPLY→REFUNDED)",
                        execute=lambda s: ord_svc.update_return_status(
                            return_id=return_id,
                            payload=SalesReturnStatusUpdateSchema(status=ReturnStatus.REFUNDED),
                            ctx=ctx,
                        ),
                    )
                )
            elif sr.status == ReturnStatus.STORED.value:
                acts.append(
                    ActionSpec(
                        label="关闭退货单(STORED→REFUNDED)",
                        execute=lambda s: ord_svc.update_return_status(
                            return_id=return_id,
                            payload=SalesReturnStatusUpdateSchema(status=ReturnStatus.REFUNDED),
                            ctx=ctx,
                        ),
                    )
                )

            return acts

        run_bfs_model_check(
            report=report,
            initial_fingerprint=_state_snapshot,
            abstract_label=_abstract_label,
            check_invariants=lambda: _check_financial_invariants(order_id, return_id=return_id),
            enumerate_actions=_actions,
            max_depth=5,
            max_states=500,
            chart_title="Refund Approval & Return Closure State Space (Bounded BFS)",
        )

        # Sub-check 3A-cancel: Unshipped order cancel_order interleaved with payment & PENDING/SUCCESS refund
        ord_cancel = ord_svc.create_order(
            payload=OrderCreateSchema(
                shop_id=shop_id,
                order_channel=OrderChannel.OFFLINE,
                customer_id=cust_id,
                paid=False,
                items=[OrderItemInput(sku_id=sku_id, quantity=Decimal("1"), unit="kg", unit_price=Decimal("100.00"))],
            ),
            ctx=ctx,
        )
        c_oid = int(ord_cancel["id"])

        def _cancel_fp():
            mm = _compute_order_ledger(c_oid)
            refs = tuple(sorted((r.status, int(r.refund_amount)) for r in mm["refunds"]))
            return (mm["order"].order_status, int(mm["order"].pay_status or 0), int(mm["cash_paid"]), int(mm["cash_refunded"]), refs)

        def _cancel_label():
            mm = _compute_order_ledger(c_oid)
            return f"{mm['order'].order_status} | 净收={int(mm['net_cash_paid'])} 退单数={len(mm['refunds'])}"

        def _cancel_actions(depth: int) -> list[ActionSpec]:
            mm = _compute_order_ledger(c_oid)
            acts: list[ActionSpec] = []
            if mm["cash_paid"] < Decimal("100"):
                acts.append(
                    ActionSpec(
                        label="未发单收款(60元)",
                        execute=lambda s: fin_svc.record_payment(
                            payload=PaymentCreateSchema(order_id=c_oid, pay_amount=Decimal("60.00"), pay_method="BANK", idempotency_key=f"fc-p-{s}"),
                            ctx=ctx,
                        ),
                    )
                )
            if len(mm["refunds"]) < 1:
                acts.append(
                    ActionSpec(
                        label="未发单申请大额退款(60元→PENDING)",
                        execute=lambda s: fin_svc.record_refund(
                            payload=RefundCreateSchema(order_id=c_oid, refund_amount=Decimal("60.00"), refund_method="BANK", idempotency_key=f"fc-r-{s}"),
                            ctx=ctx,
                        ),
                    )
                )
            for r in mm["refunds"]:
                rid = int(r.id)
                if r.status == RefundStatus.PENDING.value:
                    acts.append(
                        ActionSpec(
                            label="未发单审批通过退款",
                            execute=lambda s, tid=rid: fin_svc.approve_refund(refund_id=tid, ctx=ctx),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label="未发单驳回退款",
                            execute=lambda s, tid=rid: fin_svc.reject_refund(refund_id=tid, ctx=ctx, reason="驳回"),
                        )
                    )
            acts.append(
                ActionSpec(
                    label="尝试取消订单",
                    execute=lambda s: ord_svc.cancel_order(order_id=c_oid, ctx=ctx),
                )
            )
            return acts

        run_bfs_model_check(
            report=report,
            initial_fingerprint=_cancel_fp,
            abstract_label=_cancel_label,
            check_invariants=lambda: _check_financial_invariants(c_oid, return_id=None),
            enumerate_actions=_cancel_actions,
            max_depth=4,
            max_states=120,
        )

        db.session.remove()
        db.drop_all()


def _verify_monthly_statement_bfs(report: SuiteReport) -> None:
    """Part 3B: Exhaustive BFS over MonthlyStatement lifecycle interleaved with payment, refund, adjustment, settle."""
    app = create_verification_app()
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("50.00")

    with (
        app.app_context(),
        patch("app.services.inventory_service.today_business", return_value=BASE_DAY),
        patch("app.repositories.inventory_repo.today_business", return_value=BASE_DAY),
        patch("app.services.finance_service.today_cn", return_value=BASE_DAY),
    ):
        ctx = seed_admin_context()
        ent = LegalEntity(entity_name="月结主体")
        wh = Warehouse(warehouse_code="MSWH", warehouse_name="月结仓", is_enable=1)
        sup = Supplier(supplier_code="MSSUP", supplier_name="月结供应商", status=1)
        spu = Product(product_name="月结原料", status=1)
        db.session.add_all([ent, wh, sup, spu])
        db.session.flush()
        shop = Shop(entity_id=ent.id, shop_name="月结店铺", platform="OFFLINE")
        cust = Customer(
            customer_type=2,
            customer_name="对账客户",
            settlement_type=SettlementType.MONTHLY.value,
            monthly_due_day=15,
            credit_limit=Decimal("50000.00"),
        )
        sku = ProductSku(
            product_id=spu.id,
            sku_code="MS-SKU-01",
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
        fin_svc = FinanceService()

        inv_svc.inbound_batch(
            payload=BatchInboundSchema(
                warehouse_id=wh_id,
                sku_id=sku_id,
                inbound_type=InboundType.CG,
                batch_no="MS-B1",
                supplier_id=sup_id,
                qty=Decimal("10"),
                purchase_price=Decimal("20.0000"),
                expire_date=BASE_DAY + timedelta(days=90),
                idempotency_key="ms-b1",
            ),
            operator_id=ctx.employee_id,
            commit=True,
        )

        # Create order with created_at inside 2026-06 so generate_monthly_statements picks it up
        ord_data = ord_svc.create_order(
            payload=OrderCreateSchema(
                shop_id=shop_id,
                order_channel=OrderChannel.OFFLINE,
                customer_id=cust_id,
                paid=False,
                items=[OrderItemInput(sku_id=sku_id, quantity=Decimal("2"), unit="kg", unit_price=Decimal("50.00"))],
            ),
            ctx=ctx,
        )
        order_id = int(ord_data["id"])
        order_row = db.session.get(OrderInfo, order_id)
        from datetime import datetime
        order_row.created_at = datetime(2026, 6, 5, 10, 0, 0)
        db.session.commit()

        ord_svc.ship_order(
            payload=DeliveryCreateSchema(
                order_id=order_id,
                warehouse_id=wh_id,
                delivery_type=DeliveryType.SELF,
                logistics_company=LogisticsCompany.SF,
                shipping_cost=Decimal("0.00"),
                idempotency_key="ms-ship-1",
            ),
            operator_id=ctx.employee_id,
            ctx=ctx,
        )

        def _active_stmt() -> MonthlyStatement | None:
            return db.session.scalars(
                select(MonthlyStatement)
                .where(MonthlyStatement.deleted_at == DELETED_AT_ZERO)
                .order_by(MonthlyStatement.id.desc())
            ).first()

        def _check_stmt_invariants() -> list[tuple[str, str, str, str]]:
            errs = _check_financial_invariants(order_id, return_id=None)
            st = _active_stmt()
            if st is None:
                return errs
            m = _compute_order_ledger(order_id)
            actual_unpaid = max(max(m["receivable"], Decimal("0.00")) - max(m["net_cash_paid"], Decimal("0.00")), Decimal("0.00"))

            if (
                Decimal(st.total_amount) < 0
                or Decimal(st.refund_amount) < 0
                or Decimal(st.receivable_amount) < 0
                or Decimal(st.paid_amount) < 0
                or Decimal(st.unpaid_amount) < 0
            ):
                errs.append(
                    (
                        "REF-6",
                        "月结对账单出现负数金额字段",
                        "对账单汇总失真，无法向客户核对结算。",
                        f"statement={st.to_dict()}",
                    )
                )

            if st.status == StatementStatus.SETTLED.value and Decimal(st.unpaid_amount) != Decimal("0.00"):
                errs.append(
                    (
                        "REF-6",
                        "已结清 (SETTLED) 月结账单的 unpaid_amount 不为 0",
                        "账单状态与欠款余额矛盾。",
                        f"status=SETTLED, unpaid={st.unpaid_amount}",
                    )
                )
            if Decimal(st.unpaid_amount) == Decimal("0.00") and st.status != StatementStatus.SETTLED.value:
                errs.append(
                    (
                        "REF-6",
                        "待收余额已为 0 的月结账单未推进至 SETTLED",
                        "账单形成死锁：余额为 0 却卡在未结清状态，无法再次核销也无法结案。",
                        f"status={st.status}, unpaid={st.unpaid_amount}, actual_unpaid={actual_unpaid}",
                    )
                )
            if st.status == StatementStatus.DRAFT.value:
                expected_rec = max(Decimal(st.total_amount) - Decimal(st.refund_amount), Decimal("0.00"))
                expected_unpaid = max(expected_rec - Decimal(st.paid_amount), Decimal("0.00"))
                if Decimal(st.receivable_amount) != expected_rec or Decimal(st.unpaid_amount) != expected_unpaid or Decimal(st.unpaid_amount) != actual_unpaid:
                    errs.append(
                        (
                            "REF-6",
                            "草稿月结账单头汇总与底层订单实收/应收台账不同步",
                            "草稿账单未随收款/退款/贷项同步重算。",
                            f"st={st.to_dict()}, actual_unpaid={actual_unpaid}",
                        )
                    )
            return errs

        def _fp():
            m = _compute_order_ledger(order_id)
            st = _active_stmt()
            st_key = (
                (st.status, st.confirmed_at is not None, int(st.receivable_amount), int(st.paid_amount), int(st.unpaid_amount))
                if st is not None
                else None
            )
            refs = tuple(sorted((r.status, r.refund_method == CREDIT_MEMO_METHOD, int(r.refund_amount)) for r in m["refunds"]))
            return (int(m["order"].pay_status or 0), int(m["cash_paid"]), int(m["cash_refunded"]), int(m["credit_memo_total"]), refs, st_key)

        def _label() -> str:
            m = _compute_order_ledger(order_id)
            st = _active_stmt()
            st_s = f"账单:{st.status}(欠{int(st.unpaid_amount)})" if st else "无账单"
            return f"{st_s} | 净收={int(m['net_cash_paid'])} 应收={int(m['receivable'])}"

        def _actions(depth: int) -> list[ActionSpec]:
            m = _compute_order_ledger(order_id)
            st = _active_stmt()
            acts: list[ActionSpec] = []

            if st is None:
                acts.append(
                    ActionSpec(
                        label="生成月结对账单",
                        execute=lambda s: fin_svc.generate_monthly_statements(
                            payload=MonthlyStatementGenerateSchema(period=PERIOD, customer_id=cust_id),
                            ctx=ctx,
                        ),
                    )
                )
            else:
                st_id = int(st.id)
                if st.status in (StatementStatus.DRAFT.value, StatementStatus.PARTIAL.value) and st.confirmed_at is None:
                    acts.append(
                        ActionSpec(
                            label="确认月结对账单",
                            execute=lambda s, sid=st_id: fin_svc.confirm_monthly_statement(statement_id=sid, ctx=ctx),
                        )
                    )
                for amt in (Decimal("50.00"), Decimal("100.00")):
                    acts.append(
                        ActionSpec(
                            label=f"月结核销收款({int(amt)}元)",
                            execute=lambda s, sid=st_id, a=amt: fin_svc.settle_monthly_statement(
                                statement_id=sid,
                                payload=MonthlyStatementSettleSchema(
                                    pay_amount=a,
                                    pay_method="BANK",
                                    idempotency_key=f"fv-stl-{s}",
                                ),
                                ctx=ctx,
                            ),
                        )
                    )

            if m["cash_paid"] < Decimal("100"):
                acts.append(
                    ActionSpec(
                        label="单笔收款(50元)",
                        execute=lambda s: fin_svc.record_payment(
                            payload=PaymentCreateSchema(order_id=order_id, pay_amount=Decimal("50.00"), pay_method="BANK", idempotency_key=f"fv-spay-{s}"),
                            ctx=ctx,
                        ),
                    )
                )
            if len(m["refunds"]) < 2:
                acts.append(
                    ActionSpec(
                        label="现金退款(40元→直通)",
                        execute=lambda s: fin_svc.record_refund(
                            payload=RefundCreateSchema(order_id=order_id, refund_amount=Decimal("40.00"), refund_method="BANK", idempotency_key=f"fv-sref-{s}"),
                            ctx=ctx,
                        ),
                    )
                )
                acts.append(
                    ActionSpec(
                        label="应收坏账调整(50元→PENDING)",
                        execute=lambda s: fin_svc.record_receivable_adjustment(
                            payload=ReceivableAdjustmentSchema(
                                order_id=order_id,
                                amount=Decimal("50.00"),
                                adjust_kind=RefundKind.BAD_DEBT,
                                reason="月结坏账",
                                idempotency_key=f"fv-sadj50-{s}",
                            ),
                            ctx=ctx,
                        ),
                    )
                )
                acts.append(
                    ActionSpec(
                        label="应收折让调整(40元→直通)",
                        execute=lambda s: fin_svc.record_receivable_adjustment(
                            payload=ReceivableAdjustmentSchema(
                                order_id=order_id,
                                amount=Decimal("40.00"),
                                adjust_kind=RefundKind.PRICE_DIFF,
                                reason="月结折让",
                                idempotency_key=f"fv-sadj40-{s}",
                            ),
                            ctx=ctx,
                        ),
                    )
                )

            for r in m["refunds"]:
                if r.status == RefundStatus.PENDING.value:
                    rid = int(r.id)
                    acts.append(
                        ActionSpec(
                            label=f"审批通过待审调整({int(r.refund_amount)}元)",
                            execute=lambda s, tid=rid: fin_svc.approve_refund(refund_id=tid, ctx=ctx),
                        )
                    )
                    acts.append(
                        ActionSpec(
                            label=f"驳回待审调整({int(r.refund_amount)}元)",
                            execute=lambda s, tid=rid: fin_svc.reject_refund(refund_id=tid, ctx=ctx, reason="驳回"),
                        )
                    )

            return acts

        run_bfs_model_check(
            report=report,
            initial_fingerprint=_fp,
            abstract_label=_label,
            check_invariants=_check_stmt_invariants,
            enumerate_actions=_actions,
            max_depth=5,
            max_states=500,
            chart_title="Monthly Statement & Refund Interleaving (Bounded BFS)",
        )
        db.session.remove()
        db.drop_all()


def run_refund_state_verification() -> SuiteReport:
    """Run exhaustive BFS verification of refund approval state machine & monthly statement conservation."""
    report = SuiteReport(
        name="Suite 3: 退款状态机与资金/账单守恒不变量",
        domain="退款审批状态机 (PENDING/SUCCESS/REJECTED) / 应收贷项调整 / 退货关闭 / 订单取消 / 月结账单核销",
        method="直连真实代码的有限状态空间穷举 BFS 模型检验 (Real-Code Explicit-State BFS)",
        bounds=(
            "Part 3A: 单张月结已发订单 (pay_amount=100, 退货单=50, 审批阈值=50, 最多 2 笔退款/调整), 深度=5；"
            "Part 3A-cancel: 未发单取消与收退款交错, 深度=4；"
            "Part 3B: 月结账单生成/确认/核销/收款/现金退款/应收调整交错, 深度=5"
        ),
        assumptions=[
            "审批阈值 REFUND_APPROVAL_THRESHOLD=50.00，同时覆盖低于阈值直通 SUCCESS 与达阈值进入 PENDING 两条路径。",
            "在内存 SQLite 单线程串行验证真实服务事务；MySQL InnoDB 行锁死锁检测与多连接竞态不在单线程 BFS 覆盖范围内。",
            "金额离散化为典型分界值 (30/40/50/60/100)，覆盖部分、满额、超额及跨审批阈值边界。",
        ],
        covered_code=[
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.record_payment",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.record_refund",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.approve_refund",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.reject_refund",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.record_receivable_adjustment",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.issue_credit_memo_for_return",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService._apply_refund_posting",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.recalculate_monthly_statement",
            "xing_chen_bio_backend/app/services/finance_service.py:FinanceService.settle_monthly_statement",
            "xing_chen_bio_backend/app/services/order_service.py:OrderService.update_return_status",
            "xing_chen_bio_backend/app/services/order_service.py:OrderService.cancel_order",
        ],
        invariants=["REF-1", "REF-2", "REF-3", "REF-4", "REF-5", "REF-6", "REF-7"],
    )

    _verify_refund_approval_bfs(report)
    _verify_monthly_statement_bfs(report)
    return report
