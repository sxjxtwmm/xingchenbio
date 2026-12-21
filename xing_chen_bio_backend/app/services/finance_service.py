"""Finance service: full CRUD & settlement over order_payment, refund, brush_order_cost."""

from __future__ import annotations

from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.constants import (
    CREDIT_MEMO_METHOD,
    DELETED_AT_ZERO,
    DocPrefix,
    OrderPayStatus,
    OrderStatus,
    OrderType,
    PaymentRecordStatus,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SettlementType,
    StatementStatus,
)
from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.extensions import db
from app.models.base import _now_naive
from app.models.finance import MonthlyStatement, OrderPayment, Refund
from app.models.fulfillment import SalesReturnItem, SalesReturnNote
from app.models.order import BrushOrderCost, OrderInfo, OrderItem
from app.models.partner import Customer
from app.repositories.order_repo import OrderRepository
from app.schemas.order import (
    BrushCostCreateSchema,
    BrushCostQuerySchema,
    MonthlyStatementGenerateSchema,
    MonthlyStatementQuerySchema,
    MonthlyStatementSettleSchema,
    PaymentCreateSchema,
    PaymentQuerySchema,
    RefundCreateSchema,
    RefundQuerySchema,
)
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService
from app.utils.codegen import next_doc_no, today_cn
from app.utils.date_util import calc_monthly_due_date, natural_month_bounds


def calculate_vat_breakdown(
    amount_with_tax: Decimal,
    tax_rate: Decimal = Decimal("0.13"),
) -> tuple[Decimal, Decimal]:
    """Split a tax-inclusive amount into (amount_excl_tax, tax_amount) using China VAT rules."""
    if amount_with_tax < 0 or tax_rate < 0:
        raise BusinessError("金额和税率不能为负数")
    divisor = Decimal("1") + tax_rate
    excl = (amount_with_tax / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tax = (amount_with_tax - excl).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return excl, tax


class FinanceService:
    """Order payment records, refunds, and brush order cost settlement."""

    def __init__(self) -> None:
        self.order_repo = OrderRepository()

    def _get_order_locked(self, *, company_id: int, order_id: int) -> OrderInfo | None:
        """Fetch an order with a row lock so concurrent payment/refund cannot over-run the cap."""
        conditions = (
            OrderInfo.id == order_id,
            OrderInfo.company_id == company_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(OrderInfo).where(*conditions)
        if db.engine.dialect.name == "sqlite":
            # SQLite ignores SELECT ... FOR UPDATE; take a writer lock before reading the totals.
            db.session.execute(
                update(OrderInfo)
                .where(*conditions)
                .values(updated_at=OrderInfo.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        return db.session.scalars(stmt).first()

    @staticmethod
    def _return_note_refundable(*, company_id: int, return_id: int) -> Decimal:
        """Refundable ceiling for a sales return note: per-line rounded sum capped by order.pay_amount."""
        rows = db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
                OrderItem.quantity,
                OrderItem.unit_price,
                OrderItem.total_price,
                OrderInfo.pay_amount,
            )
            .join(OrderItem, OrderItem.id == SalesReturnItem.order_item_id)
            .join(OrderInfo, OrderInfo.id == OrderItem.order_id)
            .where(
                SalesReturnItem.company_id == company_id,
                SalesReturnItem.return_id == return_id,
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
            .group_by(
                SalesReturnItem.order_item_id,
                OrderItem.quantity,
                OrderItem.unit_price,
                OrderItem.total_price,
                OrderInfo.pay_amount,
            )
        ).all()
        if not rows:
            return Decimal("0.00")
        total = Decimal("0.00")
        order_pay_amount: Decimal | None = None
        for _oi_id, ret_qty, ord_qty, u_price, line_total, ord_pay in rows:
            if order_pay_amount is None and ord_pay is not None:
                order_pay_amount = Decimal(ord_pay)
            ret_q = Decimal(ret_qty or Decimal("0"))
            ord_q = Decimal(ord_qty or Decimal("0"))
            if ord_q > Decimal("0") and ret_q >= ord_q:
                line_val = Decimal(line_total or Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            else:
                line_val = (ret_q * Decimal(u_price or Decimal("0.0000"))).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            total += line_val
        if order_pay_amount is not None:
            total = min(total, max(order_pay_amount, Decimal("0.00")))
        return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def _get_statement_locked(
        self, *, company_id: int, statement_id: int
    ) -> MonthlyStatement | None:
        conditions = (
            MonthlyStatement.id == statement_id,
            MonthlyStatement.company_id == company_id,
            MonthlyStatement.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(MonthlyStatement).where(*conditions)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(MonthlyStatement)
                .where(*conditions)
                .values(updated_at=MonthlyStatement.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        return db.session.scalars(stmt).first()

    def recalculate_monthly_statement(
        self, *, company_id: int, statement_id: int
    ) -> MonthlyStatement | None:
        """Keep monthly statement header totals strictly synchronized after order payment/refund/cancel."""
        st = self._get_statement_locked(company_id=company_id, statement_id=statement_id)
        if st is None:
            return None
        orders = list(
            db.session.scalars(
                select(OrderInfo).where(
                    OrderInfo.company_id == company_id,
                    OrderInfo.statement_id == st.id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.order_status != OrderStatus.CANCELLED.value,
                )
            ).all()
        )
        if not orders:
            st.order_count = 0
            st.total_amount = Decimal("0.00")
            st.refund_amount = Decimal("0.00")
            st.receivable_amount = Decimal("0.00")
            st.paid_amount = Decimal("0.00")
            st.unpaid_amount = Decimal("0.00")
            if st.status == StatementStatus.DRAFT.value:
                st.soft_delete()
            return st

        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[o.id for o in orders]
        )
        total_amount = sum(
            (Decimal(o.pay_amount or Decimal("0.00")) for o in orders), Decimal("0.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        refund_amount = sum(
            (
                cash_refund_map.get(o.id, Decimal("0.00")) + credit_memo_map.get(o.id, Decimal("0.00"))
                for o in orders
            ),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        receivable = max(total_amount - refund_amount, Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        paid_amount = sum(
            (
                max(
                    paid_map.get(o.id, Decimal("0.00")) - cash_refund_map.get(o.id, Decimal("0.00")),
                    Decimal("0.00"),
                )
                for o in orders
            ),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        unpaid = max(receivable - paid_amount, Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        st.order_count = len(orders)
        st.total_amount = total_amount
        st.refund_amount = refund_amount
        st.receivable_amount = receivable
        st.paid_amount = min(paid_amount, receivable) if unpaid == Decimal("0.00") else paid_amount
        st.unpaid_amount = unpaid

        now = _now_naive()
        if unpaid <= Decimal("0.00"):
            st.status = StatementStatus.SETTLED.value
            if st.settled_at is None:
                st.settled_at = now
        elif paid_amount > Decimal("0.00"):
            st.status = StatementStatus.PARTIAL.value
            st.settled_at = None
        elif st.status in (StatementStatus.SETTLED.value, StatementStatus.PARTIAL.value):
            st.status = (
                StatementStatus.CONFIRMED.value
                if st.confirmed_at is not None
                else StatementStatus.DRAFT.value
            )
            st.settled_at = None
        return st

    def issue_credit_memo_for_return(
        self,
        *,
        company_id: int,
        order: OrderInfo,
        sr_note: SalesReturnNote,
        operator_id: int | None = None,
        commit: bool = False,
    ) -> Refund | None:
        """Auto-generate a Credit Memo (应收冲减/贷项调整) when a monthly-credit order restocks a return.

        Directly reduces the linked MonthlyStatement's receivable/unpaid amounts (even when CONFIRMED/PARTIAL)
        and net_sales without touching cash paid totals.
        """
        if order.settlement_type != SettlementType.MONTHLY.value:
            return None
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))
        if order_payable <= Decimal("0.00"):
            return None

        return_refundable = self._return_note_refundable(
            company_id=company_id, return_id=sr_note.id
        )
        if return_refundable <= Decimal("0.00"):
            return None

        return_already = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.company_id == company_id,
                    Refund.return_id == sr_note.id,
                    Refund.status == RefundStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        return_remaining = max(return_refundable - return_already, Decimal("0.00"))
        if return_remaining <= Decimal("0.00"):
            return None

        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[order.id]
        )
        cash_paid = paid_map.get(order.id, Decimal("0.00"))
        cash_refund = cash_refund_map.get(order.id, Decimal("0.00"))
        credit_memo_prev = credit_memo_map.get(order.id, Decimal("0.00"))
        receivable_before = max(order_payable - cash_refund - credit_memo_prev, Decimal("0.00"))
        net_cash_paid = max(cash_paid - cash_refund, Decimal("0.00"))
        order_unpaid_before = max(receivable_before - net_cash_paid, Decimal("0.00"))
        if order_unpaid_before <= Decimal("0.00"):
            return None

        cm_amt = min(return_remaining, order_unpaid_before).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if cm_amt <= Decimal("0.00"):
            return None

        now = _now_naive()
        cm = Refund(
            company_id=company_id,
            refund_no=next_doc_no(company_id=company_id, prefix=DocPrefix.CREDIT_MEMO.value),
            order_id=order.id,
            return_id=sr_note.id,
            refund_amount=cm_amt,
            refund_method=CREDIT_MEMO_METHOD,
            refund_time=now,
            status=RefundStatus.SUCCESS.value,
            third_party_no="",
            remark=f"退货单 {sr_note.return_no} 月结挂账自动应收冲减（贷项调整）",
        )
        db.session.add(cm)
        db.session.flush()

        # 若本退货单已通过贷项调整/已退金额全额冲抵，则自动关闭退货单为 REFUNDED
        if return_already + cm_amt >= return_refundable:
            sr_note.status = ReturnStatus.REFUNDED.value

        receivable_after = max(receivable_before - cm_amt, Decimal("0.00"))
        if receivable_after > Decimal("0.00") and net_cash_paid >= receivable_after:
            order.pay_status = OrderPayStatus.PAID.value
            if order.pay_time is None:
                order.pay_time = now
        elif receivable_after <= Decimal("0.00"):
            order.pay_status = OrderPayStatus.UNPAID.value

        if order.statement_id is not None:
            self.recalculate_monthly_statement(
                company_id=company_id, statement_id=int(order.statement_id)
            )

        AuthService.record_audit(
            company_id=company_id,
            operator_id=operator_id,
            module="finance",
            action="credit_memo_auto",
            biz_id=cm.id,
            detail={
                "credit_memo_no": cm.refund_no,
                "order_id": order.id,
                "order_no": order.order_no,
                "return_id": sr_note.id,
                "return_no": sr_note.return_no,
                "statement_id": order.statement_id,
                "amount": str(cm.refund_amount),
            },
        )
        if commit:
            db.session.commit()
        else:
            db.session.flush()
        return cm

    # --- Payments (`order_payment`) ---

    def record_payment(
        self,
        *,
        company_id: int,
        payload: PaymentCreateSchema,
    ) -> dict[str, Any]:
        order = self._get_order_locked(company_id=company_id, order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能登记收款")

        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        tp_no = (payload.third_party_no or "").strip()
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_pay_id, is_explicit_idem = IdempotencyService.check_key(
                company_id=company_id,
                biz_type="order_payment",
                explicit_key=explicit_idem_key,
                conflict_label="订单收款",
            )
            if existing_pay_id is not None:
                existing_pay = db.session.get(OrderPayment, existing_pay_id)
                if (
                    existing_pay is not None
                    and existing_pay.company_id == company_id
                    and existing_pay.order_id == order.id
                    and Decimal(existing_pay.pay_amount) == Decimal(payload.pay_amount)
                ):
                    return existing_pay.to_dict()
                raise ConflictError(f"收款幂等键「{idem_key}」已用于其他记录或金额不一致，已拦截重复提交")

        if tp_no:
            existing_pay = db.session.scalars(
                select(OrderPayment).where(
                    OrderPayment.company_id == company_id,
                    OrderPayment.third_party_no == tp_no,
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            ).first()
            if existing_pay is not None:
                if (
                    existing_pay.order_id == order.id
                    and Decimal(existing_pay.pay_amount) == Decimal(payload.pay_amount)
                ):
                    return existing_pay.to_dict()
                raise ConflictError(f"第三方收款流水号「{tp_no}」已存在且订单或金额不一致，已拦截防重复收款")
        elif not explicit_idem_key:
            pay_fingerprint = {
                "order_id": order.id,
                "pay_amount": payload.pay_amount,
                "pay_method": (payload.pay_method or "").strip(),
                "remark": (payload.remark or "").strip(),
            }
            idem_key, _, is_explicit_idem = IdempotencyService.check_key(
                company_id=company_id,
                biz_type="order_payment",
                explicit_key="",
                fingerprint_payload=pay_fingerprint,
                conflict_label="订单收款",
            )

        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[order.id]
        )
        already_paid = paid_map.get(order.id, Decimal("0.00"))
        cash_refunded = cash_refund_map.get(order.id, Decimal("0.00"))
        credit_memo_total = credit_memo_map.get(order.id, Decimal("0.00"))
        all_refunded = cash_refunded + credit_memo_total
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))

        if order_payable > Decimal("0.00") and all_refunded >= order_payable:
            raise BusinessError("该订单已全额退款或应收冲减，禁止再次收款，请重新下单")

        # 所有订单统一按净应收 (pay_amount - all_refunded) 封顶；净实收仅扣减现金退款，不重复扣减贷项冲减
        order_receivable = max(order_payable - all_refunded, Decimal("0.00"))
        pay_cap = order_receivable
        net_paid_before = max(already_paid - cash_refunded, Decimal("0.00"))
        if net_paid_before + payload.pay_amount > pay_cap:
            remaining = max(pay_cap - net_paid_before, Decimal("0.00"))
            raise BusinessError(
                f"累计净收款金额 ({net_paid_before + payload.pay_amount:.2f}) 不能超过订单净应收上限 ({pay_cap:.2f})，当前剩余可收 {remaining:.2f}"
            )

        now = _now_naive()
        payment = OrderPayment(
            company_id=company_id,
            pay_no=next_doc_no(company_id=company_id, prefix=DocPrefix.PAYMENT.value),
            order_id=order.id,
            pay_amount=payload.pay_amount,
            pay_method=payload.pay_method,
            pay_time=now,
            status=PaymentRecordStatus.SUCCESS.value,
            third_party_no=tp_no,
            remark=payload.remark,
        )
        try:
            with db.session.begin_nested():
                db.session.add(payment)
                db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            if tp_no:
                raise ConflictError(
                    f"第三方收款流水号「{tp_no}」可能已被其他订单并发使用，数据库唯一约束已拦截重复入账"
                ) from exc
            raise ConflictError("收款流水号并发冲突或收款请求重复，请刷新后重试") from exc
        IdempotencyService.record_key(
            company_id=company_id,
            biz_type="order_payment",
            effective_key=idem_key,
            biz_id=payment.id,
            is_explicit=is_explicit_idem,
            conflict_label="收款幂等键",
        )

        net_paid_after = net_paid_before + payload.pay_amount
        if order_receivable > Decimal("0.00") and net_paid_after >= order_receivable:
            order.pay_status = OrderPayStatus.PAID.value
            order.pay_time = now
        else:
            order.pay_status = OrderPayStatus.UNPAID.value

        if order.statement_id is not None:
            st = self._get_statement_locked(
                company_id=company_id, statement_id=int(order.statement_id)
            )
            if st is not None:
                is_locked_snapshot = (
                    st.confirmed_at is not None
                    or st.status in (StatementStatus.CONFIRMED.value, StatementStatus.SETTLED.value)
                )
                if not is_locked_snapshot:
                    self.recalculate_monthly_statement(
                        company_id=company_id, statement_id=st.id
                    )
                else:
                    # 已确认账单保留应收/退款快照，仅推进实收金额、实际待收与核销状态
                    st_orders = list(
                        db.session.scalars(
                            select(OrderInfo).where(
                                OrderInfo.company_id == company_id,
                                OrderInfo.statement_id == st.id,
                                OrderInfo.deleted_at == DELETED_AT_ZERO,
                                OrderInfo.order_status != OrderStatus.CANCELLED.value,
                            )
                        ).all()
                    )
                    pm, crm, cmm = self._order_cash_and_credit_maps(
                        company_id=company_id, order_ids=[o.id for o in st_orders]
                    )
                    actual_unpaid = Decimal("0.00")
                    for so in st_orders:
                        cash_r = crm.get(so.id, Decimal("0.00"))
                        all_r = cash_r + cmm.get(so.id, Decimal("0.00"))
                        rec = max(Decimal(so.pay_amount or Decimal("0.00")) - all_r, Decimal("0.00"))
                        np = max(pm.get(so.id, Decimal("0.00")) - cash_r, Decimal("0.00"))
                        actual_unpaid += max(rec - np, Decimal("0.00"))
                    actual_unpaid = actual_unpaid.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    st.paid_amount = (
                        Decimal(st.paid_amount or Decimal("0.00")) + Decimal(payload.pay_amount)
                    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    st.unpaid_amount = actual_unpaid
                    if actual_unpaid <= Decimal("0.00"):
                        st.status = StatementStatus.SETTLED.value
                        if st.settled_at is None:
                            st.settled_at = now
                    else:
                        st.status = StatementStatus.PARTIAL.value

        AuthService.record_audit(
            company_id=company_id,
            module="finance",
            action="record_payment",
            biz_id=payment.id,
            detail={
                "pay_no": payment.pay_no,
                "order_id": order.id,
                "order_no": order.order_no,
                "pay_amount": str(payment.pay_amount),
                "pay_method": payment.pay_method,
            },
        )
        db.session.commit()
        return payment.to_dict()

    def list_payments(
        self, *, company_id: int, query: PaymentQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(OrderPayment).where(OrderPayment.company_id == company_id)
        if query.order_id is not None:
            stmt = stmt.where(OrderPayment.order_id == query.order_id)
        if query.status is not None:
            stmt = stmt.where(OrderPayment.status == query.status)
        if query.keyword:
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                OrderPayment.pay_no.ilike(like) | OrderPayment.third_party_no.ilike(like)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(OrderPayment.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return [r.to_dict() for r in rows], total

    # --- Refunds (`refund`) ---

    def record_refund(
        self,
        *,
        company_id: int,
        payload: RefundCreateSchema,
    ) -> dict[str, Any]:
        if (payload.refund_method or "").strip().lower() == CREDIT_MEMO_METHOD:
            raise BusinessError("月结应收冲减（credit_memo）由退货入库自动生成，请勿手动登记为现金退款")
        order = self._get_order_locked(company_id=company_id, order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")

        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        tp_no = (payload.third_party_no or "").strip()
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_ref_id, is_explicit_idem = IdempotencyService.check_key(
                company_id=company_id,
                biz_type="order_refund",
                explicit_key=explicit_idem_key,
                conflict_label="订单退款",
            )
            if existing_ref_id is not None:
                existing_ref = db.session.get(Refund, existing_ref_id)
                if (
                    existing_ref is not None
                    and existing_ref.company_id == company_id
                    and existing_ref.order_id == order.id
                    and Decimal(existing_ref.refund_amount) == Decimal(payload.refund_amount)
                ):
                    return existing_ref.to_dict()
                raise ConflictError(f"退款幂等键「{idem_key}」已用于其他记录或金额不一致，已拦截重复提交")

        if tp_no:
            existing_ref = db.session.scalars(
                select(Refund).where(
                    Refund.company_id == company_id,
                    Refund.third_party_no == tp_no,
                    Refund.status == RefundStatus.SUCCESS.value,
                )
            ).first()
            if existing_ref is not None:
                if (
                    existing_ref.order_id == order.id
                    and Decimal(existing_ref.refund_amount) == Decimal(payload.refund_amount)
                ):
                    return existing_ref.to_dict()
                raise ConflictError(f"第三方退款流水号「{tp_no}」已存在且订单或金额不一致，已拦截防重复退款")
        elif not explicit_idem_key:
            ref_fingerprint = {
                "order_id": order.id,
                "return_id": payload.return_id,
                "refund_amount": payload.refund_amount,
                "refund_method": (payload.refund_method or "").strip(),
                "remark": (payload.remark or "").strip(),
            }
            idem_key, _, is_explicit_idem = IdempotencyService.check_key(
                company_id=company_id,
                biz_type="order_refund",
                explicit_key="",
                fingerprint_payload=ref_fingerprint,
                conflict_label="订单退款",
            )

        sr_note: SalesReturnNote | None = None
        if payload.return_id is not None:
            sr_conds = (
                SalesReturnNote.id == payload.return_id,
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            )
            sr_stmt = select(SalesReturnNote).where(*sr_conds).execution_options(
                populate_existing=True
            )
            if db.engine.dialect.name == "sqlite":
                db.session.execute(
                    update(SalesReturnNote)
                    .where(*sr_conds)
                    .values(updated_at=SalesReturnNote.updated_at)
                    .execution_options(synchronize_session=False)
                )
            else:
                sr_stmt = sr_stmt.with_for_update()
            sr_note = db.session.scalars(sr_stmt).first()
            if sr_note is None:
                raise NotFoundError("关联退货单不存在")
            if sr_note.order_id != order.id:
                raise BusinessError("关联退货单不属于当前销售订单")
            if sr_note.status == ReturnStatus.REJECTED.value:
                raise BusinessError("该退货单已驳回，不能据此登记退款；如属补偿退款请使用无退货单的直接退款")
            if sr_note.status == ReturnStatus.REFUNDED.value:
                raise BusinessError("该退货单已全额退款关闭，不能重复登记退款")

        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[order.id]
        )
        paid_total = paid_map.get(order.id, Decimal("0.00"))
        cash_refunded = cash_refund_map.get(order.id, Decimal("0.00"))
        credit_memo_total = credit_memo_map.get(order.id, Decimal("0.00"))
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))
        # 现金退款只能退"实际收到的现金（扣除已退现金）"，不能把应收贷项冲减当现金退
        cash_refundable = paid_total - cash_refunded
        if payload.refund_amount > cash_refundable:
            raise BusinessError(
                f"累计现金退款金额 ({cash_refunded + payload.refund_amount:.2f}) 不能超过订单实收金额 "
                f"({paid_total:.2f})，当前剩余可退 {max(cash_refundable, Decimal('0.00')):.2f}"
            )
        if order_payable > Decimal("0.00") and (
            cash_refunded + credit_memo_total + payload.refund_amount > order_payable
        ):
            rem_total = max(order_payable - cash_refunded - credit_memo_total, Decimal("0.00"))
            raise BusinessError(
                f"累计退款与应收冲减总额 ({cash_refunded + credit_memo_total + payload.refund_amount:.2f}) "
                f"不能超过订单应付总额 ({order_payable:.2f})，当前剩余可退 {rem_total:.2f}"
            )

        # Refunds linked to a return note must not exceed that note's refundable value (including credit memos),
        # and the note is only closed (REFUNDED) once it has been fully refunded.
        return_refunded_before = Decimal("0.00")
        return_refundable = Decimal("0.00")
        if sr_note is not None:
            return_refunded_before = Decimal(
                db.session.scalar(
                    select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                        Refund.company_id == company_id,
                        Refund.return_id == sr_note.id,
                        Refund.status == RefundStatus.SUCCESS.value,
                    )
                )
                or Decimal("0.00")
            )
            return_refundable = self._return_note_refundable(
                company_id=company_id, return_id=sr_note.id
            )
            if return_refunded_before + payload.refund_amount > return_refundable:
                raise BusinessError(
                    f"本次退款金额 ({payload.refund_amount:.2f}) 超过退货单可退金额，"
                    f"已退/已冲减 {return_refunded_before:.2f}，可退上限 {return_refundable:.2f}"
                )

        now = _now_naive()
        refund = Refund(
            company_id=company_id,
            refund_no=next_doc_no(company_id=company_id, prefix=DocPrefix.REFUND.value),
            order_id=order.id,
            return_id=payload.return_id,
            refund_amount=payload.refund_amount,
            refund_method=payload.refund_method,
            refund_time=now,
            status=RefundStatus.SUCCESS.value,
            third_party_no=tp_no,
            remark=payload.remark,
        )
        try:
            with db.session.begin_nested():
                db.session.add(refund)
                db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            if tp_no:
                raise ConflictError(
                    f"第三方退款流水号「{tp_no}」可能已被其他订单并发使用，数据库唯一约束已拦截重复退款"
                ) from exc
            raise ConflictError("退款流水号并发冲突或退款请求重复，请刷新后重试") from exc
        IdempotencyService.record_key(
            company_id=company_id,
            biz_type="order_refund",
            effective_key=idem_key,
            biz_id=refund.id,
            is_explicit=is_explicit_idem,
            conflict_label="退款幂等键",
        )

        # 退款后按"净收款 vs 净应收"回写订单付款状态
        net_paid = paid_total - (cash_refunded + payload.refund_amount)
        receivable_after = max(
            order_payable - (cash_refunded + credit_memo_total + payload.refund_amount),
            Decimal("0.00"),
        )
        if net_paid <= Decimal("0.00"):
            order.pay_status = OrderPayStatus.UNPAID.value
        elif receivable_after > Decimal("0.00") and net_paid >= receivable_after:
            order.pay_status = OrderPayStatus.PAID.value

        if sr_note is not None:
            if sr_note.status == ReturnStatus.REJECTED.value:
                raise BusinessError("已驳回的退货单不能关联退款")
            fully_refunded = (
                return_refundable > Decimal("0.00")
                and return_refunded_before + payload.refund_amount >= return_refundable
            )
            if fully_refunded:
                # 仅当退货单已完成质检入库(STORED)，或全为无需退货的仅退款(REFUND_ONLY)时才自动关闭为 REFUNDED，
                # 防止跳过质检入库导致库存永不回补
                has_physical_return = (
                    db.session.scalar(
                        select(func.count(SalesReturnItem.id)).where(
                            SalesReturnItem.company_id == company_id,
                            SalesReturnItem.return_id == sr_note.id,
                            SalesReturnItem.return_type == int(ReturnType.RETURN_AND_REFUND),
                        )
                    )
                    or 0
                ) > 0
                if sr_note.status == ReturnStatus.STORED.value or not has_physical_return:
                    sr_note.status = ReturnStatus.REFUNDED.value

        db.session.flush()
        if order.statement_id is not None:
            st = self._get_statement_locked(
                company_id=company_id, statement_id=int(order.statement_id)
            )
            if st is not None:
                is_locked_snapshot = (
                    st.confirmed_at is not None
                    or st.status in (StatementStatus.CONFIRMED.value, StatementStatus.SETTLED.value)
                )
                if not is_locked_snapshot:
                    self.recalculate_monthly_statement(
                        company_id=company_id, statement_id=st.id
                    )
                else:
                    # 已确认/已结清的对账单保留原快照，不静默覆盖，记录财务审计留痕
                    AuthService.record_audit(
                        company_id=company_id,
                        module="finance",
                        action="post_statement_refund",
                        biz_id=st.id,
                        detail={
                            "statement_no": st.statement_no,
                            "statement_status": st.status,
                            "order_id": order.id,
                            "refund_id": refund.id,
                            "refund_no": refund.refund_no,
                            "refund_amount": str(refund.refund_amount),
                            "note": "已确认/已结算账单保留原快照，事后退款单独留痕，建议红冲或下期抵扣",
                        },
                    )
        AuthService.record_audit(
            company_id=company_id,
            module="finance",
            action="record_refund",
            biz_id=refund.id,
            detail={
                "refund_no": refund.refund_no,
                "order_id": order.id,
                "return_id": payload.return_id,
                "refund_amount": str(refund.refund_amount),
            },
        )
        db.session.commit()
        return refund.to_dict()

    def list_refunds(
        self, *, company_id: int, query: RefundQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(Refund).where(Refund.company_id == company_id)
        if query.order_id is not None:
            stmt = stmt.where(Refund.order_id == query.order_id)
        if query.return_id is not None:
            stmt = stmt.where(Refund.return_id == query.return_id)
        if query.status:
            stmt = stmt.where(Refund.status == query.status)
        if query.keyword:
            stmt = stmt.where(Refund.refund_no.ilike(f"%{query.keyword}%"))
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(Refund.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return [r.to_dict() for r in rows], total

    # --- Brush Order Costs (`brush_order_cost`) ---

    def record_brush_cost(
        self,
        *,
        company_id: int,
        payload: BrushCostCreateSchema,
    ) -> dict[str, Any]:
        order = self._get_order_locked(company_id=company_id, order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单禁止登记刷单费用")
        if order.statement_id is not None:
            raise BusinessError("该订单已纳入月结对账单，禁止事后标记为刷单")

        existing = db.session.scalars(
            select(BrushOrderCost).where(
                BrushOrderCost.company_id == company_id,
                BrushOrderCost.order_id == order.id,
            )
        ).first()
        if existing is not None:
            raise BusinessError("该订单已录入过刷单费用，请勿重复提交")

        was_normal_active = (
            order.is_exclude_stat == 0
            and order.order_status != OrderStatus.CANCELLED.value
        )
        order.order_type = OrderType.BRUSH.value
        order.is_exclude_stat = 1
        if was_normal_active and order.customer_id is not None:
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == order.customer_id,
                    Customer.company_id == company_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if customer is not None and (customer.order_count or 0) > 0:
                customer.order_count = int(customer.order_count) - 1

        total_cost = (
            payload.principal_amount + payload.commission_amount + payload.shipping_cost
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        now = _now_naive()
        cost = BrushOrderCost(
            company_id=company_id,
            shop_id=order.shop_id,
            order_id=order.id,
            principal_amount=payload.principal_amount,
            commission_amount=payload.commission_amount,
            shipping_cost=payload.shipping_cost,
            total_cost=total_cost,
            pay_status=payload.pay_status,
            settled_time=now if payload.pay_status == 1 else None,
            remark=payload.remark,
        )
        db.session.add(cost)
        db.session.flush()
        AuthService.record_audit(
            company_id=company_id,
            module="finance",
            action="record_brush_cost",
            biz_id=cost.id,
            detail={
                "order_id": order.id,
                "total_cost": str(cost.total_cost),
                "pay_status": cost.pay_status,
            },
        )
        db.session.commit()
        return cost.to_dict()

    def list_brush_costs(
        self, *, company_id: int, query: BrushCostQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(BrushOrderCost).where(BrushOrderCost.company_id == company_id)
        if query.shop_id is not None:
            stmt = stmt.where(BrushOrderCost.shop_id == query.shop_id)
        if query.pay_status is not None:
            stmt = stmt.where(BrushOrderCost.pay_status == query.pay_status)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(BrushOrderCost.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return [r.to_dict() for r in rows], total

    def settle_brush_cost(self, *, company_id: int, cost_id: int) -> dict[str, Any]:
        conds = (
            BrushOrderCost.id == cost_id,
            BrushOrderCost.company_id == company_id,
        )
        stmt = select(BrushOrderCost).where(*conds)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(BrushOrderCost)
                .where(*conds)
                .values(updated_at=BrushOrderCost.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        cost = db.session.scalars(stmt).first()
        if cost is None:
            raise NotFoundError("刷单费用记录不存在")
        if cost.pay_status == 1:
            return cost.to_dict()
        cost.pay_status = 1
        cost.settled_time = _now_naive()
        AuthService.record_audit(
            company_id=company_id,
            module="finance",
            action="settle_brush_cost",
            biz_id=cost.id,
            detail={"order_id": cost.order_id, "total_cost": str(cost.total_cost)},
        )
        db.session.commit()
        return cost.to_dict()

    # --- Monthly Statements (`monthly_statement`) & FIFO Batch Settlement ---

    @staticmethod
    def _order_cash_and_credit_maps(
        *, company_id: int, order_ids: list[int]
    ) -> tuple[dict[int, Decimal], dict[int, Decimal], dict[int, Decimal]]:
        """Return (cash_paid_map, cash_refund_map, credit_memo_map) per order_id."""
        if not order_ids:
            return {}, {}, {}
        paid_map = {
            int(oid): Decimal(amt or Decimal("0.00"))
            for oid, amt in db.session.execute(
                select(OrderPayment.order_id, func.sum(OrderPayment.pay_amount))
                .where(
                    OrderPayment.company_id == company_id,
                    OrderPayment.order_id.in_(order_ids),
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
                .group_by(OrderPayment.order_id)
            ).all()
        }
        cash_refund_map: dict[int, Decimal] = {}
        credit_memo_map: dict[int, Decimal] = {}
        for oid, method, amt in db.session.execute(
            select(Refund.order_id, Refund.refund_method, func.sum(Refund.refund_amount))
            .where(
                Refund.company_id == company_id,
                Refund.order_id.in_(order_ids),
                Refund.status == RefundStatus.SUCCESS.value,
            )
            .group_by(Refund.order_id, Refund.refund_method)
        ).all():
            oid_i = int(oid)
            dec_amt = Decimal(amt or Decimal("0.00"))
            if (method or "").strip().lower() == CREDIT_MEMO_METHOD:
                credit_memo_map[oid_i] = credit_memo_map.get(oid_i, Decimal("0.00")) + dec_amt
            else:
                cash_refund_map[oid_i] = cash_refund_map.get(oid_i, Decimal("0.00")) + dec_amt
        return paid_map, cash_refund_map, credit_memo_map

    @classmethod
    def _order_money_maps(
        cls, *, company_id: int, order_ids: list[int]
    ) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
        paid_map, cash_refund_map, credit_memo_map = cls._order_cash_and_credit_maps(
            company_id=company_id, order_ids=order_ids
        )
        all_refund_map: dict[int, Decimal] = {}
        for oid in set(cash_refund_map.keys()) | set(credit_memo_map.keys()):
            all_refund_map[oid] = cash_refund_map.get(oid, Decimal("0.00")) + credit_memo_map.get(
                oid, Decimal("0.00")
            )
        return paid_map, all_refund_map

    def _enrich_statements(
        self, *, company_id: int, rows: list[MonthlyStatement]
    ) -> list[dict[str, Any]]:
        if not rows:
            return []
        cust_ids = {r.customer_id for r in rows}
        cust_map = {
            int(cid): (str(name or ""), int(due_day or 15), Decimal(limit or Decimal("0.00")))
            for cid, name, due_day, limit in db.session.execute(
                select(
                    Customer.id,
                    Customer.customer_name,
                    Customer.monthly_due_day,
                    Customer.credit_limit,
                ).where(Customer.company_id == company_id, Customer.id.in_(cust_ids))
            ).all()
        }
        today = today_cn()
        result: list[dict[str, Any]] = []
        for r in rows:
            d = r.to_dict()
            cname, due_day, limit = cust_map.get(r.customer_id, ("", 15, Decimal("0.00")))
            unpaid = Decimal(r.unpaid_amount or Decimal("0.00"))
            is_overdue = bool(
                r.status != StatementStatus.SETTLED.value
                and unpaid > Decimal("0.00")
                and r.due_date is not None
                and r.due_date < today
            )
            d["customer_name"] = cname
            d["monthly_due_day"] = due_day
            d["credit_limit"] = str(limit.quantize(Decimal("0.01")))
            d["is_overdue"] = is_overdue
            d["overdue_days"] = (today - r.due_date).days if is_overdue and r.due_date else 0
            result.append(d)
        return result

    def generate_monthly_statements(
        self,
        *,
        company_id: int,
        payload: MonthlyStatementGenerateSchema,
    ) -> dict[str, Any]:
        """Generate natural-month billing statements for unbilled monthly-credit orders."""
        try:
            start_day, end_day = natural_month_bounds(payload.period)
        except ValueError as exc:
            raise BusinessError(str(exc)) from exc

        start_dt = datetime.combine(start_day, time.min)
        end_dt = datetime.combine(end_day, time.max)

        ord_conds = [
            OrderInfo.company_id == company_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.is_exclude_stat == 0,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
            OrderInfo.settlement_type == SettlementType.MONTHLY.value,
            OrderInfo.statement_id.is_(None),
            OrderInfo.created_at >= start_dt,
            OrderInfo.created_at <= end_dt,
        ]
        if payload.customer_id is not None:
            ord_conds.append(OrderInfo.customer_id == payload.customer_id)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(OrderInfo)
                .where(*ord_conds)
                .values(updated_at=OrderInfo.updated_at)
                .execution_options(synchronize_session=False)
            )
        ord_stmt = select(OrderInfo).where(*ord_conds).order_by(
            OrderInfo.created_at.asc(), OrderInfo.id.asc()
        )
        if db.engine.dialect.name != "sqlite":
            ord_stmt = ord_stmt.with_for_update()
        orders = list(db.session.scalars(ord_stmt).all())
        if not orders:
            raise BusinessError(f"账期 {payload.period} 内暂无待出账的月结订单")

        orders_by_cust: dict[int, list[OrderInfo]] = {}
        for o in orders:
            if o.customer_id is not None:
                orders_by_cust.setdefault(int(o.customer_id), []).append(o)

        customers = {
            c.id: c
            for c in db.session.scalars(
                select(Customer).where(
                    Customer.company_id == company_id,
                    Customer.id.in_(orders_by_cust.keys()),
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[o.id for o in orders]
        )

        created_statements: list[MonthlyStatement] = []
        now = _now_naive()
        for cid, cust_orders in orders_by_cust.items():
            cust = customers.get(cid)
            due_day = int(cust.monthly_due_day or 15) if cust else 15
            due_dt = calc_monthly_due_date(start_day, due_day)

            total_amount = sum(
                (Decimal(o.pay_amount or Decimal("0.00")) for o in cust_orders), Decimal("0.00")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            refund_amount = sum(
                (
                    cash_refund_map.get(o.id, Decimal("0.00"))
                    + credit_memo_map.get(o.id, Decimal("0.00"))
                    for o in cust_orders
                ),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            receivable = max(total_amount - refund_amount, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            paid_amount = sum(
                (
                    max(
                        paid_map.get(o.id, Decimal("0.00"))
                        - cash_refund_map.get(o.id, Decimal("0.00")),
                        Decimal("0.00"),
                    )
                    for o in cust_orders
                ),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            unpaid = max(receivable - paid_amount, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

            if unpaid <= Decimal("0.00"):
                init_status = StatementStatus.SETTLED.value
            elif paid_amount > Decimal("0.00"):
                init_status = StatementStatus.PARTIAL.value
            else:
                init_status = StatementStatus.DRAFT.value

            st = MonthlyStatement(
                company_id=company_id,
                statement_no=next_doc_no(company_id=company_id, prefix=DocPrefix.STATEMENT.value),
                customer_id=cid,
                period=payload.period,
                order_count=len(cust_orders),
                total_amount=total_amount,
                refund_amount=refund_amount,
                receivable_amount=receivable,
                paid_amount=paid_amount,
                unpaid_amount=unpaid,
                due_date=due_dt,
                status=init_status,
                remark=payload.remark.strip(),
                settled_at=now if init_status == StatementStatus.SETTLED.value else None,
            )
            db.session.add(st)
            db.session.flush()

            for o in cust_orders:
                o.statement_id = st.id
                if o.due_date is None:
                    o.due_date = due_dt

            AuthService.record_audit(
                company_id=company_id,
                module="finance",
                action="generate_monthly_statement",
                biz_id=st.id,
                detail={
                    "statement_no": st.statement_no,
                    "customer_id": cid,
                    "period": payload.period,
                    "order_count": st.order_count,
                    "receivable_amount": str(st.receivable_amount),
                },
            )
            created_statements.append(st)

        db.session.commit()
        return {
            "count": len(created_statements),
            "statements": self._enrich_statements(company_id=company_id, rows=created_statements),
        }

    def list_monthly_statements(
        self, *, company_id: int, query: MonthlyStatementQuerySchema
    ) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
        today = today_cn()
        base = select(MonthlyStatement).where(
            MonthlyStatement.company_id == company_id,
            MonthlyStatement.deleted_at == DELETED_AT_ZERO,
        )
        stmt = base
        if query.period:
            stmt = stmt.where(MonthlyStatement.period == query.period)
        if query.customer_id is not None:
            stmt = stmt.where(MonthlyStatement.customer_id == query.customer_id)
        if query.status is not None:
            stmt = stmt.where(MonthlyStatement.status == query.status.value)
        if query.keyword:
            stmt = stmt.where(MonthlyStatement.statement_no.ilike(f"%{query.keyword}%"))
        if query.overdue_only:
            stmt = stmt.where(
                MonthlyStatement.status != StatementStatus.SETTLED.value,
                MonthlyStatement.unpaid_amount > Decimal("0.00"),
                MonthlyStatement.due_date < today,
            )

        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(MonthlyStatement.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )

        # Summary KPI across all active statements in company
        all_open = list(
            db.session.scalars(
                base.where(
                    MonthlyStatement.status != StatementStatus.SETTLED.value,
                    MonthlyStatement.unpaid_amount > Decimal("0.00"),
                )
            ).all()
        )
        total_unpaid = sum((Decimal(s.unpaid_amount) for s in all_open), Decimal("0.00"))
        total_overdue = sum(
            (Decimal(s.unpaid_amount) for s in all_open if s.due_date and s.due_date < today),
            Decimal("0.00"),
        )
        overdue_count = sum(1 for s in all_open if s.due_date and s.due_date < today)
        summary = {
            "total_unpaid": str(total_unpaid.quantize(Decimal("0.01"))),
            "total_overdue": str(total_overdue.quantize(Decimal("0.01"))),
            "open_count": len(all_open),
            "overdue_count": overdue_count,
        }
        return self._enrich_statements(company_id=company_id, rows=rows), total, summary

    def get_monthly_statement_detail(
        self, *, company_id: int, statement_id: int
    ) -> dict[str, Any]:
        st = db.session.scalars(
            select(MonthlyStatement).where(
                MonthlyStatement.id == statement_id,
                MonthlyStatement.company_id == company_id,
                MonthlyStatement.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if st is None:
            raise NotFoundError("月结账单不存在")

        orders = list(
            db.session.scalars(
                select(OrderInfo)
                .where(
                    OrderInfo.company_id == company_id,
                    OrderInfo.statement_id == st.id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.order_status != OrderStatus.CANCELLED.value,
                )
                .order_by(OrderInfo.created_at.asc(), OrderInfo.id.asc())
            ).all()
        )
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[o.id for o in orders]
        )
        order_rows = []
        for o in orders:
            pay_amt = Decimal(o.pay_amount or Decimal("0.00"))
            cash_ref = cash_refund_map.get(o.id, Decimal("0.00"))
            cm_amt = credit_memo_map.get(o.id, Decimal("0.00"))
            ref_amt = cash_ref + cm_amt
            rec_amt = max(pay_amt - ref_amt, Decimal("0.00"))
            paid_amt = max(paid_map.get(o.id, Decimal("0.00")) - cash_ref, Decimal("0.00"))
            unpaid_amt = max(rec_amt - paid_amt, Decimal("0.00"))
            order_rows.append(
                {
                    "order_id": o.id,
                    "order_no": o.order_no,
                    "order_date": o.created_at.strftime("%Y-%m-%d") if o.created_at else "",
                    "order_status": o.order_status,
                    "pay_status": o.pay_status,
                    "pay_amount": str(pay_amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "refund_amount": str(ref_amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "credit_memo_amount": str(cm_amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "receivable_amount": str(rec_amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "paid_amount": str(paid_amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "unpaid_amount": str(unpaid_amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "remark": o.remark or "",
                }
            )
        data = self._enrich_statements(company_id=company_id, rows=[st])[0]
        data["orders"] = order_rows
        return data

    def confirm_monthly_statement(
        self, *, company_id: int, statement_id: int
    ) -> dict[str, Any]:
        st = self._get_statement_locked(company_id=company_id, statement_id=statement_id)
        if st is None:
            raise NotFoundError("月结账单不存在")
        if st.status == StatementStatus.SETTLED.value:
            raise BusinessError("该账单已结清，无需重复确认")
        if st.status == StatementStatus.DRAFT.value or (
            st.status == StatementStatus.PARTIAL.value and st.confirmed_at is None
        ):
            if st.status == StatementStatus.DRAFT.value:
                st.status = StatementStatus.CONFIRMED.value
            st.confirmed_at = _now_naive()
            AuthService.record_audit(
                company_id=company_id,
                module="finance",
                action="confirm_monthly_statement",
                biz_id=st.id,
                detail={"statement_no": st.statement_no, "status": st.status},
            )
            db.session.commit()
        return self._enrich_statements(company_id=company_id, rows=[st])[0]

    def settle_monthly_statement(
        self,
        *,
        company_id: int,
        statement_id: int,
        payload: MonthlyStatementSettleSchema,
    ) -> dict[str, Any]:
        """Allocate a lump-sum monthly payment across statement orders in FIFO order."""
        st = self._get_statement_locked(company_id=company_id, statement_id=statement_id)
        if st is None:
            raise NotFoundError("月结账单不存在")
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        tp_no = (payload.third_party_no or "").strip()
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_st_id, is_explicit_idem = IdempotencyService.check_key(
                company_id=company_id,
                biz_type="monthly_settle",
                explicit_key=explicit_idem_key,
                conflict_label="月结核销",
            )
            if existing_st_id is not None:
                raise ConflictError(f"月结核销幂等键「{idem_key}」已处理，已拦截防重复核销")
        elif not tp_no:
            settle_fingerprint = {
                "statement_id": st.id,
                "pay_amount": payload.pay_amount,
                "pay_method": (payload.pay_method or "").strip(),
                "remark": (payload.remark or "").strip(),
            }
            idem_key, _, is_explicit_idem = IdempotencyService.check_key(
                company_id=company_id,
                biz_type="monthly_settle",
                explicit_key="",
                fingerprint_payload=settle_fingerprint,
                conflict_label="月结核销",
            )
        if st.status == StatementStatus.DRAFT.value:
            raise BusinessError("草稿状态的月结账单需先确认后再核销收款")
        if st.status == StatementStatus.SETTLED.value or Decimal(st.unpaid_amount) <= Decimal("0.00"):
            raise BusinessError("该月结账单已全部结清")

        pay_amt = Decimal(payload.pay_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if pay_amt > Decimal(st.unpaid_amount):
            raise BusinessError(
                f"本次收款金额 ({pay_amt:.2f}) 不能超过账单待收余额 ({Decimal(st.unpaid_amount):.2f})"
            )

        ord_stmt = (
            select(OrderInfo)
            .where(
                OrderInfo.company_id == company_id,
                OrderInfo.statement_id == st.id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
            .order_by(OrderInfo.created_at.asc(), OrderInfo.id.asc())
        )
        if db.engine.dialect.name != "sqlite":
            ord_stmt = ord_stmt.with_for_update()
        orders = list(db.session.scalars(ord_stmt).all())
        tp_no = (payload.third_party_no or "").strip()
        if tp_no:
            dup_settle_pay = db.session.scalar(
                select(OrderPayment.id).where(
                    OrderPayment.company_id == company_id,
                    OrderPayment.third_party_no == tp_no,
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            )
            if dup_settle_pay is not None:
                raise ConflictError(f"月结核销第三方流水号「{tp_no}」已处理，已拦截防重复核销")
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            company_id=company_id, order_ids=[o.id for o in orders]
        )

        # 校验账单内订单当前实际可核销总额（若存在事后退款或应收冲减，防止多收款无流水承载）
        allocatable_total = Decimal("0.00")
        for o in orders:
            cash_r = cash_refund_map.get(o.id, Decimal("0.00"))
            all_r = cash_r + credit_memo_map.get(o.id, Decimal("0.00"))
            rec = max(Decimal(o.pay_amount or Decimal("0.00")) - all_r, Decimal("0.00"))
            alr = max(paid_map.get(o.id, Decimal("0.00")) - cash_r, Decimal("0.00"))
            allocatable_total += max(rec - alr, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        allocatable_total = allocatable_total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if allocatable_total <= Decimal("0.00"):
            raise BusinessError("该月结账单关联订单已无实际待收余额（可能已通过退款、应收冲减或单笔收款结清）")
        if pay_amt > allocatable_total:
            raise BusinessError(
                f"本次核销金额 ({pay_amt:.2f}) 超过账单内订单实际待收总额 ({allocatable_total:.2f})"
                "（可能存在事后退款），请按实际待收金额核销"
            )

        now = _now_naive()
        remaining = pay_amt
        allocations: list[dict[str, Any]] = []

        for o in orders:
            if remaining <= Decimal("0.00"):
                break
            cash_r = cash_refund_map.get(o.id, Decimal("0.00"))
            all_r = cash_r + credit_memo_map.get(o.id, Decimal("0.00"))
            receivable = max(
                Decimal(o.pay_amount or Decimal("0.00")) - all_r,
                Decimal("0.00"),
            )
            already = max(paid_map.get(o.id, Decimal("0.00")) - cash_r, Decimal("0.00"))
            order_unpaid = max(receivable - already, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if order_unpaid <= Decimal("0.00"):
                continue

            take = min(remaining, order_unpaid).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            p = OrderPayment(
                company_id=company_id,
                pay_no=next_doc_no(company_id=company_id, prefix=DocPrefix.PAYMENT.value),
                order_id=o.id,
                pay_amount=take,
                pay_method=payload.pay_method,
                pay_time=now,
                status=PaymentRecordStatus.SUCCESS.value,
                third_party_no=tp_no,
                remark=f"月结账单 {st.statement_no} 核销"
                + (f"；{payload.remark.strip()}" if payload.remark.strip() else ""),
            )
            db.session.add(p)
            remaining = (remaining - take).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            if already + take >= receivable:
                o.pay_status = OrderPayStatus.PAID.value
                o.pay_time = now

            allocations.append(
                {
                    "order_id": o.id,
                    "order_no": o.order_no,
                    "allocated_amount": str(take),
                    "pay_no": p.pay_no,
                    "fully_paid": (already + take >= receivable),
                }
            )

        IdempotencyService.record_key(
            company_id=company_id,
            biz_type="monthly_settle",
            effective_key=idem_key,
            biz_id=st.id,
            is_explicit=is_explicit_idem,
            conflict_label="月结核销幂等键",
        )

        applied = (pay_amt - remaining).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        st.paid_amount = (Decimal(st.paid_amount or Decimal("0.00")) + applied).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        # 按订单实际剩余待收更新待收余额：若账单确认后存在事后退款，收齐实际余款后可正常结清，同时保留原确认应收快照
        st.unpaid_amount = max(
            allocatable_total - applied,
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if st.unpaid_amount <= Decimal("0.00"):
            st.status = StatementStatus.SETTLED.value
            st.settled_at = now
        else:
            st.status = StatementStatus.PARTIAL.value

        post_refund_offset = max(
            Decimal(st.receivable_amount or Decimal("0.00")) - Decimal(st.paid_amount) - Decimal(st.unpaid_amount),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        AuthService.record_audit(
            company_id=company_id,
            module="finance",
            action="settle_monthly_statement",
            biz_id=st.id,
            detail={
                "statement_no": st.statement_no,
                "pay_amount": str(applied),
                "post_refund_offset": str(post_refund_offset),
                "pay_method": payload.pay_method,
                "third_party_no": payload.third_party_no,
                "allocated_orders": len(allocations),
                "status": st.status,
            },
        )
        db.session.commit()

        result = self._enrich_statements(company_id=company_id, rows=[st])[0]
        result["allocations"] = allocations
        return result
