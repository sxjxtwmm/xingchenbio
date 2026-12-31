"""Finance service: full CRUD & settlement over order_payment, refund, brush_order_cost."""

from __future__ import annotations

from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal
import json
from typing import Any

from flask import current_app
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.constants import (
    CREDIT_MEMO_METHOD,
    DataScope,
    DELETED_AT_ZERO,
    DocPrefix,
    OrderPayStatus,
    OrderStatus,
    OrderType,
    PaymentRecordStatus,
    RefundKind,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SettlementType,
    StatementStatus,
)
from app.core.context import RequestContext
from app.core.exceptions import (
    BusinessError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from app.extensions import db
from app.models.auth import AuditLog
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
    ReceivableAdjustmentSchema,
    RefundCreateSchema,
    RefundQuerySchema,
)
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService
from app.utils.codegen import next_doc_no, today_cn
from app.utils.date_util import calc_monthly_due_date, natural_month_bounds
from app.utils.query_util import escape_like
from app.utils.tx_util import transactional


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

    def _get_order_locked(self, *, order_id: int) -> OrderInfo | None:
        """Fetch an order with a row lock so concurrent payment/refund cannot over-run the cap."""
        conditions = (
            OrderInfo.id == order_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
        )
        stmt = (
            select(OrderInfo)
            .where(*conditions)
            .execution_options(populate_existing=True)
        )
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

    # --- 数据权限（P2-1） ---

    @staticmethod
    def _is_company_scope(ctx: RequestContext | None) -> bool:
        """超管 / 公司数据范围 / 无上下文的内部系统调用均不做行级限制。"""
        return (
            ctx is None
            or ctx.is_super_admin
            or ctx.data_scope == DataScope.COMPANY.value
        )

    def _assert_order_in_scope(self, order: OrderInfo, ctx: RequestContext | None) -> None:
        """单笔收退款/刷单写操作：校验订单归属，防止 SHOP/SELF 角色操作他人单据。"""
        if self._is_company_scope(ctx):
            return
        AuthService.assert_record_in_scope(
            ctx=ctx,
            employee_id=order.employee_id,
            shop_id=order.shop_id,
        )

    def _infer_refund_kind(self, *, return_id: int | None) -> str:
        """未显式指定退款性质时，按关联退货单明细类型推断；无退货单记为 OTHER。"""
        if return_id is None:
            return RefundKind.OTHER.value
        physical_count = db.session.scalar(
            select(func.count())
            .select_from(SalesReturnItem)
            .where(
                SalesReturnItem.return_id == return_id,
                or_(
                    SalesReturnItem.return_type == int(ReturnType.RETURN_AND_REFUND),
                    SalesReturnItem.return_type.is_(None),
                ),
            )
        )
        if physical_count:
            return RefundKind.RETURN_GOODS.value
        qty_only_count = db.session.scalar(
            select(func.count())
            .select_from(SalesReturnItem)
            .where(
                SalesReturnItem.return_id == return_id,
                SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
            )
        )
        if qty_only_count:
            return RefundKind.REFUND_ONLY_QTY.value
        return RefundKind.OTHER.value

    @staticmethod
    def _manual_or_adjustment_refund_expr() -> Any:
        return or_(
            Refund.return_id.is_(None),
            func.lower(func.coalesce(Refund.refund_method, "")) != CREDIT_MEMO_METHOD,
        )

    def _refund_needs_approval(
        self, amount: Decimal, *, order_id: int | None = None
    ) -> bool:
        try:
            threshold = current_app.config.get("REFUND_APPROVAL_THRESHOLD")
        except RuntimeError:
            threshold = None
        if threshold is None:
            return False
        threshold_dec = Decimal(threshold)
        if threshold_dec <= Decimal("0"):
            return False
        amount_dec = Decimal(amount)
        if amount_dec >= threshold_dec:
            return True
        if order_id is None:
            return False
        prior_manual = Decimal(
            db.session.scalar(
                select(
                    func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))
                ).where(
                    Refund.order_id == order_id,
                    Refund.status.in_(
                        (
                            RefundStatus.PROCESSING.value,
                            RefundStatus.SUCCESS.value,
                        )
                    ),
                    self._manual_or_adjustment_refund_expr(),
                )
            )
            or Decimal("0.00")
        )
        return (prior_manual + amount_dec) >= threshold_dec

    def _load_refund_return_note(
        self, *, return_id: int | None, order_id: int
    ) -> SalesReturnNote | None:
        """加锁加载退款关联退货单并校验归属/状态；无 return_id 返回 None。"""
        if return_id is None:
            return None
        sr_conds = (
            SalesReturnNote.id == return_id,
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
        if sr_note.order_id != order_id:
            raise BusinessError("关联退货单不属于当前销售订单")
        if sr_note.status == ReturnStatus.REJECTED.value:
            raise BusinessError("该退货单已驳回，不能据此登记退款；如属补偿退款请使用无退货单的直接退款")
        if sr_note.status == ReturnStatus.REFUNDED.value:
            raise BusinessError("该退货单已全额退款关闭，不能重复登记退款")
        return sr_note

    def _check_refund_limits(
        self, *, order: OrderInfo, amount: Decimal, sr_note: SalesReturnNote | None
    ) -> dict[str, Decimal]:
        """退款金额上限终校：现金可退、订单应付总额、退货单可退金额。

        只统计 SUCCESS 退款；PENDING 待审退款不占用额度，因此审批通过时必须在订单行锁内
        重新调用本方法做终校，防止待审期间其他退款已把可退额度占满。
        """
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            order_ids=[order.id]
        )
        paid_total = paid_map.get(order.id, Decimal("0.00"))
        cash_refunded = cash_refund_map.get(order.id, Decimal("0.00"))
        credit_memo_total = credit_memo_map.get(order.id, Decimal("0.00"))
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))

        cash_refundable = paid_total - cash_refunded
        if amount > cash_refundable:
            raise BusinessError(
                f"累计现金退款金额 ({cash_refunded + amount:.2f}) 不能超过订单实收金额 "
                f"({paid_total:.2f})，当前剩余可退 {max(cash_refundable, Decimal('0.00')):.2f}"
            )
        if order_payable > Decimal("0.00") and (
            cash_refunded + credit_memo_total + amount > order_payable
        ):
            rem_total = max(order_payable - cash_refunded - credit_memo_total, Decimal("0.00"))
            raise BusinessError(
                f"累计退款与应收冲减总额 ({cash_refunded + credit_memo_total + amount:.2f}) "
                f"不能超过订单应付总额 ({order_payable:.2f})，当前剩余可退 {rem_total:.2f}"
            )

        return_refunded_before = Decimal("0.00")
        return_refundable = Decimal("0.00")
        if sr_note is not None:
            return_refunded_before = Decimal(
                db.session.scalar(
                    select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                        Refund.return_id == sr_note.id,
                        Refund.status == RefundStatus.SUCCESS.value,
                    )
                )
                or Decimal("0.00")
            )
            return_refundable = self._return_note_refundable(return_id=sr_note.id)
            if return_refunded_before + amount > return_refundable:
                raise BusinessError(
                    f"本次退款金额 ({amount:.2f}) 超过退货单可退金额，"
                    f"已退/已冲减 {return_refunded_before:.2f}，可退上限 {return_refundable:.2f}"
                )

        return {
            "paid_total": paid_total,
            "cash_refunded": cash_refunded,
            "credit_memo_total": credit_memo_total,
            "order_payable": order_payable,
            "return_refunded_before": return_refunded_before,
            "return_refundable": return_refundable,
        }

    def _check_adjustment_limits(
        self, *, order: OrderInfo, amount: Decimal
    ) -> dict[str, Decimal]:
        """应收贷项调整（非现金）额度终校：只能冲减尚未收回的赊销余额。

        与现金退款不同，上限不是净实收，而是“应收 - 净已收现金”的未收部分；
        超出部分对应已收款项，必须走现金退款，不能挂应收冲减。
        """
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            order_ids=[order.id]
        )
        cash_paid = paid_map.get(order.id, Decimal("0.00"))
        cash_refunded = cash_refund_map.get(order.id, Decimal("0.00"))
        credit_memo_total = credit_memo_map.get(order.id, Decimal("0.00"))
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))

        receivable_before = max(
            order_payable - cash_refunded - credit_memo_total, Decimal("0.00")
        )
        net_cash_paid = max(cash_paid - cash_refunded, Decimal("0.00"))
        unpaid_before = max(receivable_before - net_cash_paid, Decimal("0.00"))

        if Decimal(amount) > unpaid_before:
            cash_part = Decimal(amount) - unpaid_before
            raise BusinessError(
                f"应收贷项调整只能冲减尚未收回的赊销余额 {unpaid_before:.2f}；"
                f"本次超出的 {cash_part:.2f} 对应已收款项，如需减免应走现金退款，"
                f"不能挂应收冲减。"
            )

        return {
            "paid_total": cash_paid,
            "cash_refunded": cash_refunded,
            "credit_memo_total": credit_memo_total,
            "order_payable": order_payable,
            "return_refunded_before": Decimal("0.00"),
            "return_refundable": Decimal("0.00"),
        }

    def _get_refund_locked(self, refund_id: int) -> Refund | None:
        """按固定加锁顺序（先 OrderInfo 后 Refund）在订单锁内重载退款行。

        MySQL 使用 SELECT ... FOR UPDATE；SQLite 无行锁，用一次自赋值 UPDATE
        触发写锁并配合 populate_existing 避免 REPEATABLE READ 旧快照。
        """
        conditions = [Refund.id == refund_id]
        stmt = (
            select(Refund)
            .where(*conditions)
            .execution_options(populate_existing=True)
        )
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(Refund)
                .where(*conditions)
                .values(updated_at=Refund.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        return db.session.scalars(stmt).first()

    def _apply_refund_posting(
        self,
        *,
        order: OrderInfo,
        sr_note: SalesReturnNote | None,
        refund: Refund,
        limits: dict[str, Decimal],
        reduces_cash: bool = True,
        operator_id: int | None = None,
    ) -> None:
        """退款/贷项成功入账后的付款状态、退货单关闭与月结对账单联动（仅 SUCCESS 调用）。

        reduces_cash=True 表示现金退款（同时减少净收款）；False 表示应收贷项调整
        （credit_memo，只冲应收、不退现金，净收款不变）。
        """
        amount = Decimal(refund.refund_amount)
        paid_total = limits["paid_total"]
        cash_refunded = limits["cash_refunded"]
        credit_memo_total = limits["credit_memo_total"]
        order_payable = limits["order_payable"]
        return_refunded_before = limits["return_refunded_before"]
        return_refundable = limits["return_refundable"]

        cash_out = amount if reduces_cash else Decimal("0.00")
        net_paid = paid_total - (cash_refunded + cash_out)
        receivable_after = max(
            order_payable - (cash_refunded + credit_memo_total + amount),
            Decimal("0.00"),
        )
        if net_paid <= Decimal("0.00"):
            order.pay_status = OrderPayStatus.UNPAID.value
        elif net_paid >= receivable_after:
            # 去掉 receivable_after>0 限制：部分实收 + 贷项/退款把剩余应收冲为 0 时
            # 也应推进为已结清，并补写支付时间，避免订单长期挂 PARTIAL/UNPAID。
            order.pay_status = OrderPayStatus.PAID.value
            if order.pay_time is None:
                order.pay_time = _now_naive()

        if sr_note is not None:
            fully_refunded = (
                return_refundable > Decimal("0.00")
                and return_refunded_before + amount >= return_refundable
            )
            if fully_refunded:
                # 仅当退货单已完成质检入库(STORED)，或全为无需退货的仅退款(REFUND_ONLY)时才自动关闭，
                # 防止跳过质检入库导致库存永不回补
                has_physical_return = (
                    db.session.scalar(
                        select(func.count(SalesReturnItem.id)).where(
                            SalesReturnItem.return_id == sr_note.id,
                            or_(
                                SalesReturnItem.return_type == int(ReturnType.RETURN_AND_REFUND),
                                SalesReturnItem.return_type.is_(None),
                            ),
                        )
                    )
                    or 0
                ) > 0
                if sr_note.status == ReturnStatus.STORED.value or not has_physical_return:
                    sr_note.status = ReturnStatus.REFUNDED.value

        db.session.flush()
        if order.statement_id is not None:
            st = self._get_statement_locked(statement_id=int(order.statement_id))
            if st is not None:
                is_locked_snapshot = (
                    st.confirmed_at is not None
                    or st.status in (StatementStatus.CONFIRMED.value, StatementStatus.SETTLED.value)
                )
                # 应收贷项（退货自动冲减、坏账/折让调整，reduces_cash=False）必须同步
                # 冲减已确认账单的实际待收并在结清时推进 SETTLED；否则账单头仍挂旧欠款、
                # 状态卡在 CONFIRMED/PARTIAL，而月结核销因实际待收为 0 拒绝核销，形成死锁。
                # 现金退款发生在已确认/已结清账单上仍保留原快照，走审计红冲/下期抵扣。
                if not is_locked_snapshot or not reduces_cash:
                    self.recalculate_monthly_statement(
                        statement_id=st.id, operator_id=operator_id
                    )
                else:
                    # 已确认/已结清账单保留原快照，不静默覆盖，记录财务审计留痕
                    AuthService.record_audit(
                        operator_id=operator_id,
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

    def _assert_company_finance(self, ctx: RequestContext | None, action: str) -> None:
        """月结/批量等客户级聚合功能无法按店铺拆分金额，收口为公司数据范围。"""
        if not self._is_company_scope(ctx):
            raise PermissionDeniedError(
                f"{action}属于公司级财务功能，当前店铺/个人数据范围无权操作"
            )

    def _scoped_order_id_select(self, ctx: RequestContext | None):
        """返回当前范围可见订单 ID 的查询；公司范围或内部调用返回 None 表示不加过滤。

        收退款/刷单表均通过 order_id 关联订单，因此统一复用订单的店铺/员工归属。
        """
        if self._is_company_scope(ctx):
            return None
        order_ids = select(OrderInfo.id).where(OrderInfo.deleted_at == DELETED_AT_ZERO)
        return AuthService.apply_data_scope_filter(
            order_ids,
            ctx=ctx,
            employee_col=OrderInfo.employee_id,
            shop_col=OrderInfo.shop_id,
        )

    @staticmethod
    def _return_note_refundable(
        *, return_id: int, physical_only: bool = False
    ) -> Decimal:
        """Refundable ceiling for a sales return note: per-line rounded sum capped by order.pay_amount."""
        conds = [
            SalesReturnItem.return_id == return_id,
            OrderItem.deleted_at == DELETED_AT_ZERO,
        ]
        if physical_only:
            conds.append(
                SalesReturnItem.return_type == int(ReturnType.RETURN_AND_REFUND)
            )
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
            .where(*conds)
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
        self, *, statement_id: int
    ) -> MonthlyStatement | None:
        conditions = (
            MonthlyStatement.id == statement_id,
            MonthlyStatement.deleted_at == DELETED_AT_ZERO,
        )
        stmt = (
            select(MonthlyStatement)
            .where(*conditions)
            .execution_options(populate_existing=True)
        )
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

    @staticmethod
    def _isolated_statement_cash_refund_ids(*, statement_id: int) -> set[int]:
        raw_details = db.session.scalars(
            select(AuditLog.detail_json).where(
                AuditLog.module == "finance",
                AuditLog.action == "post_statement_refund",
                AuditLog.biz_id == str(statement_id),
            )
        ).all()
        ids: set[int] = set()
        for raw in raw_details:
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            rid = data.get("refund_id") if isinstance(data, dict) else None
            if rid is not None:
                try:
                    ids.add(int(rid))
                except (TypeError, ValueError):
                    pass
        return ids

    @staticmethod
    def _statement_audit_snapshot(st: MonthlyStatement) -> dict[str, Any]:
        return {
            "order_count": int(st.order_count or 0),
            "total_amount": str(
                Decimal(st.total_amount or Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            ),
            "refund_amount": str(
                Decimal(st.refund_amount or Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            ),
            "receivable_amount": str(
                Decimal(st.receivable_amount or Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            ),
            "paid_amount": str(
                Decimal(st.paid_amount or Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            ),
            "unpaid_amount": str(
                Decimal(st.unpaid_amount or Decimal("0.00")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            ),
            "status": st.status,
            "is_deleted": st.is_deleted,
        }

    def recalculate_monthly_statement(
        self, *, statement_id: int, operator_id: int | None = None
    ) -> MonthlyStatement | None:
        """Keep monthly statement header totals strictly synchronized after order payment/refund/cancel."""
        st = self._get_statement_locked(statement_id=statement_id)
        if st is None:
            return None
        before_state = self._statement_audit_snapshot(st)
        orders = list(
            db.session.scalars(
                select(OrderInfo).where(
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
            after_state = self._statement_audit_snapshot(st)
            if after_state != before_state:
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="finance",
                    action="recalculate_monthly_statement",
                    biz_id=st.id,
                    detail={
                        "statement_no": st.statement_no,
                        "before": before_state,
                        "after": after_state,
                    },
                )
            return st

        is_locked_snapshot = (
            st.confirmed_at is not None
            or st.status
            in (StatementStatus.CONFIRMED.value, StatementStatus.SETTLED.value)
        )
        if is_locked_snapshot:
            isolated_refund_ids = self._isolated_statement_cash_refund_ids(
                statement_id=st.id
            )
            paid_map, cash_refund_map, credit_memo_map = (
                self._order_cash_and_credit_maps(
                    order_ids=[o.id for o in orders],
                    exclude_cash_refund_ids=isolated_refund_ids,
                    cash_refund_cutoff=st.confirmed_at,
                )
            )
        else:
            paid_map, cash_refund_map, credit_memo_map = (
                self._order_cash_and_credit_maps(order_ids=[o.id for o in orders])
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

        after_state = self._statement_audit_snapshot(st)
        if after_state != before_state:
            AuthService.record_audit(
                operator_id=operator_id,
                module="finance",
                action="recalculate_monthly_statement",
                biz_id=st.id,
                detail={
                    "statement_no": st.statement_no,
                    "before": before_state,
                    "after": after_state,
                },
            )
        return st

    def issue_credit_memo_for_return(
        self,
        *,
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
            return_id=sr_note.id, physical_only=True
        )
        if return_refundable <= Decimal("0.00"):
            return None

        has_refund_only = (
            db.session.scalar(
                select(func.count(SalesReturnItem.id)).where(
                    SalesReturnItem.return_id == sr_note.id,
                    or_(
                        SalesReturnItem.return_type
                        != int(ReturnType.RETURN_AND_REFUND),
                        SalesReturnItem.return_type.is_(None),
                    ),
                )
            )
            or 0
        ) > 0

        return_already = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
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
            order_ids=[order.id]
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
            refund_no=next_doc_no(prefix=DocPrefix.CREDIT_MEMO.value),
            order_id=order.id,
            return_id=sr_note.id,
            refund_amount=cm_amt,
            refund_method=CREDIT_MEMO_METHOD,
            refund_time=now,
            status=RefundStatus.SUCCESS.value,
            refund_kind=RefundKind.RETURN_GOODS.value,
            third_party_no="",
            remark=f"退货单 {sr_note.return_no} 月结挂账自动应收冲减（贷项调整）",
            created_by=operator_id,
        )
        db.session.add(cm)
        db.session.flush()

        if not has_refund_only and return_already + cm_amt >= return_refundable:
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
                statement_id=int(order.statement_id),
                operator_id=operator_id,
            )

        AuthService.record_audit(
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

    @transactional
    def record_payment(
        self,
        *,
        payload: PaymentCreateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_locked(order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")
        self._assert_order_in_scope(order, ctx)
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能登记收款")

        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        tp_no = (payload.third_party_no or "").strip()
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_pay_id, is_explicit_idem = IdempotencyService.check_key(
                biz_type="order_payment",
                explicit_key=explicit_idem_key,
                conflict_label="订单收款",
            )
            if existing_pay_id is not None:
                existing_pay = db.session.get(OrderPayment, existing_pay_id)
                if (
                    existing_pay is not None
                    and existing_pay.order_id == order.id
                    and Decimal(existing_pay.pay_amount) == Decimal(payload.pay_amount)
                ):
                    return existing_pay.to_dict()
                raise ConflictError(f"收款幂等键「{idem_key}」已用于其他记录或金额不一致，已拦截重复提交")

        if tp_no:
            existing_pay = db.session.scalars(
                select(OrderPayment).where(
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
                biz_type="order_payment",
                explicit_key="",
                fingerprint_payload=pay_fingerprint,
                conflict_label="订单收款",
            )

        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            order_ids=[order.id]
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
            pay_no=next_doc_no(prefix=DocPrefix.PAYMENT.value),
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
                statement_id=int(order.statement_id)
            )
            if st is not None:
                is_locked_snapshot = (
                    st.confirmed_at is not None
                    or st.status in (StatementStatus.CONFIRMED.value, StatementStatus.SETTLED.value)
                )
                if not is_locked_snapshot:
                    self.recalculate_monthly_statement(
                        statement_id=st.id,
                        operator_id=ctx.employee_id if ctx else None,
                    )
                else:
                    # 已确认账单保留应收/退款快照，仅推进实收金额、实际待收与核销状态
                    st_orders = list(
                        db.session.scalars(
                            select(OrderInfo).where(
                                OrderInfo.statement_id == st.id,
                                OrderInfo.deleted_at == DELETED_AT_ZERO,
                                OrderInfo.order_status != OrderStatus.CANCELLED.value,
                            )
                        ).all()
                    )
                    pm, crm, cmm = self._order_cash_and_credit_maps(
                        order_ids=[o.id for o in st_orders]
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
            operator_id=ctx.employee_id if ctx else None,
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

    @staticmethod
    def _enrich_order_refs(
        rows: list[dict[str, Any]], *, include_return_no: bool = False
    ) -> list[dict[str, Any]]:
        if not rows:
            return rows
        order_ids = {int(r["order_id"]) for r in rows if r.get("order_id")}
        order_map: dict[int, tuple[str, int | None]] = {}
        cust_ids: set[int] = set()
        if order_ids:
            for oid, ono, cid in db.session.execute(
                select(OrderInfo.id, OrderInfo.order_no, OrderInfo.customer_id).where(
                    OrderInfo.id.in_(order_ids)
                )
            ).all():
                cid_val = int(cid) if cid is not None else None
                order_map[int(oid)] = (str(ono or ""), cid_val)
                if cid_val is not None:
                    cust_ids.add(cid_val)
        cust_map: dict[int, str] = {}
        if cust_ids:
            for cid, cname in db.session.execute(
                select(Customer.id, Customer.customer_name).where(Customer.id.in_(cust_ids))
            ).all():
                cust_map[int(cid)] = str(cname or "")
        return_map: dict[int, str] = {}
        if include_return_no:
            return_ids = {int(r["return_id"]) for r in rows if r.get("return_id")}
            if return_ids:
                for rid, rno in db.session.execute(
                    select(SalesReturnNote.id, SalesReturnNote.return_no).where(
                        SalesReturnNote.id.in_(return_ids)
                    )
                ).all():
                    return_map[int(rid)] = str(rno or "")
        for r in rows:
            oid = int(r["order_id"]) if r.get("order_id") else 0
            ono, cid = order_map.get(oid, ("", None))
            r["order_no"] = ono
            r["customer_id"] = cid
            r["customer_name"] = cust_map.get(cid, "") if cid is not None else ""
            if include_return_no:
                rid = int(r["return_id"]) if r.get("return_id") else 0
                r["return_no"] = return_map.get(rid, "") if rid else ""
        return rows

    def list_payments(
        self, *, query: PaymentQuerySchema, ctx: RequestContext | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(OrderPayment).where()
        visible_order_ids = self._scoped_order_id_select(ctx)
        if visible_order_ids is not None:
            stmt = stmt.where(OrderPayment.order_id.in_(visible_order_ids))
        if query.order_id is not None:
            stmt = stmt.where(OrderPayment.order_id == query.order_id)
        if query.status is not None:
            stmt = stmt.where(OrderPayment.status == query.status)
        if query.keyword:
            like = escape_like(query.keyword)
            stmt = stmt.where(
                OrderPayment.pay_no.ilike(like, escape="\\") | OrderPayment.third_party_no.ilike(like, escape="\\")
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(OrderPayment.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return self._enrich_order_refs([r.to_dict() for r in rows]), total

    # --- Refunds (`refund`) ---

    @transactional
    def record_refund(
        self,
        *,
        payload: RefundCreateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        if (payload.refund_method or "").strip().lower() == CREDIT_MEMO_METHOD:
            raise BusinessError("月结应收冲减（credit_memo）由退货入库自动生成，请勿手动登记为现金退款")
        order = self._get_order_locked(order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")
        self._assert_order_in_scope(order, ctx)

        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        tp_no = (payload.third_party_no or "").strip()
        refund_kind = (
            payload.refund_kind.value
            if payload.refund_kind is not None
            else self._infer_refund_kind(return_id=payload.return_id)
        )
        ref_fingerprint_payload = {
            "order_id": order.id,
            "return_id": payload.return_id,
            "refund_amount": payload.refund_amount,
            "refund_method": (payload.refund_method or "").strip(),
            "refund_kind": refund_kind,
            "third_party_no": tp_no,
            "remark": (payload.remark or "").strip(),
        }
        request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="order_refund",
            fingerprint_payload=ref_fingerprint_payload,
        )
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_ref_id, is_explicit_idem = IdempotencyService.check_key(
                biz_type="order_refund",
                explicit_key=explicit_idem_key,
                conflict_label="订单退款",
            )
            if existing_ref_id is not None:
                if not IdempotencyService.fingerprint_matches(
                    biz_type="order_refund",
                    effective_key=idem_key,
                    expected_fingerprint=request_fingerprint,
                ):
                    raise ConflictError(
                        f"退款幂等键「{idem_key}」已用于不同参数的请求，已拦截重复提交"
                    )
                existing_ref = db.session.get(Refund, existing_ref_id)
                if (
                    existing_ref is not None
                    and existing_ref.order_id == order.id
                    and existing_ref.return_id == payload.return_id
                    and Decimal(existing_ref.refund_amount) == Decimal(payload.refund_amount)
                    and (existing_ref.refund_method or "").strip()
                    == (payload.refund_method or "").strip()
                    and (existing_ref.refund_kind or "") == refund_kind
                    and (existing_ref.remark or "").strip() == (payload.remark or "").strip()
                    and (
                        existing_ref.status == RefundStatus.REJECTED.value
                        or (existing_ref.third_party_no or "") == tp_no
                    )
                ):
                    return existing_ref.to_dict()
                raise ConflictError(
                    f"退款幂等键「{idem_key}」已用于其他记录或参数不一致，已拦截重复提交"
                )

        if tp_no:
            existing_ref = db.session.scalars(
                select(Refund).where(
                    Refund.third_party_no == tp_no,
                    Refund.status.in_(
                        [RefundStatus.SUCCESS.value, RefundStatus.PENDING.value]
                    ),
                )
            ).first()
            if existing_ref is not None:
                if (
                    existing_ref.order_id == order.id
                    and existing_ref.return_id == payload.return_id
                    and Decimal(existing_ref.refund_amount) == Decimal(payload.refund_amount)
                    and (existing_ref.refund_method or "").strip()
                    == (payload.refund_method or "").strip()
                    and (existing_ref.refund_kind or "") == refund_kind
                    and (existing_ref.remark or "").strip() == (payload.remark or "").strip()
                ):
                    return existing_ref.to_dict()
                raise ConflictError(
                    f"第三方退款流水号「{tp_no}」已存在且请求参数不一致，已拦截防重复退款"
                )
        elif not explicit_idem_key:
            idem_key, _, is_explicit_idem = IdempotencyService.check_key(
                biz_type="order_refund",
                explicit_key="",
                fingerprint_payload=ref_fingerprint_payload,
                conflict_label="订单退款",
            )

        sr_note = self._load_refund_return_note(
            return_id=payload.return_id, order_id=order.id
        )
        # 申请时即做一次金额上限预检（仅统计已入账 SUCCESS 退款）；
        # 若进入待审，审批通过时还会在订单行锁内重新终校，防止待审期间额度被占用。
        limits = self._check_refund_limits(
            order=order, amount=payload.refund_amount, sr_note=sr_note
        )

        needs_approval = self._refund_needs_approval(
            payload.refund_amount, order_id=order.id
        )
        initial_status = (
            RefundStatus.PENDING.value if needs_approval else RefundStatus.SUCCESS.value
        )

        now = _now_naive()
        refund = Refund(
            refund_no=next_doc_no(prefix=DocPrefix.REFUND.value),
            order_id=order.id,
            return_id=payload.return_id,
            refund_amount=payload.refund_amount,
            refund_method=payload.refund_method,
            # 待审退款尚未实际出钱，refund_time 留到审批通过时写入
            refund_time=now if not needs_approval else None,
            status=initial_status,
            refund_kind=refund_kind,
            third_party_no=tp_no,
            remark=payload.remark,
            created_by=ctx.employee_id if ctx is not None else None,
            created_user_id=ctx.user_id if ctx is not None else None,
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
            biz_type="order_refund",
            effective_key=idem_key,
            biz_id=refund.id,
            is_explicit=is_explicit_idem,
            conflict_label="退款幂等键",
            request_fingerprint=request_fingerprint,
        )

        operator_id = ctx.employee_id if ctx is not None else None
        if needs_approval:
            # 待管理员复核：不回写付款状态、不关闭退货单、不冲减账单，仅记录申请审计；
            # 审批通过时在 approve_refund 内重新终校并执行 _apply_refund_posting。
            AuthService.record_audit(
                operator_id=operator_id,
                module="finance",
                action="apply_refund_pending",
                biz_id=refund.id,
                detail={
                    "refund_no": refund.refund_no,
                    "order_id": order.id,
                    "return_id": payload.return_id,
                    "refund_amount": str(refund.refund_amount),
                    "refund_kind": refund_kind,
                    "note": "达到大额退款审核阈值，等待 finance:approve 审批",
                },
            )
        else:
            self._apply_refund_posting(
                order=order,
                sr_note=sr_note,
                refund=refund,
                limits=limits,
                operator_id=operator_id,
            )
            AuthService.record_audit(
                operator_id=operator_id,
                module="finance",
                action="record_refund",
                biz_id=refund.id,
                detail={
                    "refund_no": refund.refund_no,
                    "order_id": order.id,
                    "return_id": payload.return_id,
                    "refund_amount": str(refund.refund_amount),
                    "refund_kind": refund_kind,
                },
            )
        db.session.commit()
        return refund.to_dict()

    @transactional
    def approve_refund(
        self,
        *,
        refund_id: int,
        ctx: RequestContext | None = None,
        remark: str = "",
    ) -> dict[str, Any]:
        """审批通过一笔 PENDING 退款：订单行锁 + 退款行锁内重新终校后正式入账。"""
        order_id = db.session.scalar(
            select(Refund.order_id).where(Refund.id == refund_id)
        )
        if order_id is None:
            raise NotFoundError("退款单不存在")
        # 固定加锁顺序：先锁订单，再锁退款行，避免审批/驳回/收款并发交叉死锁。
        order = self._get_order_locked(order_id=int(order_id))
        if order is None:
            raise NotFoundError("销售订单不存在")
        self._assert_order_in_scope(order, ctx)

        refund = self._get_refund_locked(refund_id)
        if refund is None:
            raise NotFoundError("退款单不存在")

        if refund.status == RefundStatus.SUCCESS.value:
            # 幂等：重复审批通过直接返回首次结果
            return refund.to_dict()
        if refund.status != RefundStatus.PENDING.value:
            raise BusinessError(f"退款单当前状态为 {refund.status}，不能审批通过")

        if ctx is not None and not ctx.is_super_admin:
            same_user = (
                refund.created_user_id is not None
                and ctx.user_id is not None
                and int(refund.created_user_id) == int(ctx.user_id)
            )
            same_emp = (
                refund.created_by is not None
                and ctx.employee_id is not None
                and int(refund.created_by) == int(ctx.employee_id)
            )
            if same_user or same_emp:
                raise PermissionDeniedError("审批人与退款/调整申请人不能为同一人（禁止自审）")

        # 无退货单的 credit_memo 是应收调整（坏账/折让/赔偿），走未收赊销额度终校、
        # 不退现金；其余为现金/退货退款，走实收与退货可退额度终校。
        is_credit_adjustment = (
            refund.refund_method == CREDIT_MEMO_METHOD and refund.return_id is None
        )
        if is_credit_adjustment:
            sr_note = None
            reduces_cash = False
            limits = self._check_adjustment_limits(
                order=order, amount=Decimal(refund.refund_amount)
            )
        else:
            sr_note = self._load_refund_return_note(
                return_id=refund.return_id, order_id=order.id
            )
            reduces_cash = True
            # 审批时终校：待审期间可能已有其他退款/贷项冲减占用额度，超额则抛错回滚，退款仍为 PENDING
            limits = self._check_refund_limits(
                order=order, amount=Decimal(refund.refund_amount), sr_note=sr_note
            )

        now = _now_naive()
        refund.status = RefundStatus.SUCCESS.value
        refund.refund_time = now
        refund.reviewed_by = ctx.employee_id if ctx is not None else None
        refund.reviewed_at = now
        refund.review_remark = (remark or "").strip()[:255]
        db.session.flush()

        operator_id = ctx.employee_id if ctx is not None else None
        self._apply_refund_posting(
            order=order,
            sr_note=sr_note,
            refund=refund,
            limits=limits,
            reduces_cash=reduces_cash,
            operator_id=operator_id,
        )
        AuthService.record_audit(
            operator_id=operator_id,
            module="finance",
            action="approve_refund",
            biz_id=refund.id,
            detail={
                "refund_no": refund.refund_no,
                "order_id": order.id,
                "return_id": refund.return_id,
                "statement_id": order.statement_id,
                "refund_amount": str(refund.refund_amount),
                "refund_method": refund.refund_method,
                "refund_kind": refund.refund_kind,
                "review_remark": refund.review_remark,
            },
        )
        db.session.commit()
        return refund.to_dict()

    @transactional
    def reject_refund(
        self,
        *,
        refund_id: int,
        ctx: RequestContext | None = None,
        reason: str,
    ) -> dict[str, Any]:
        """驳回一笔 PENDING 退款；不产生任何资金/库存/账单副作用，退货单仍可重新发起退款。"""
        order_id = db.session.scalar(
            select(Refund.order_id).where(Refund.id == refund_id)
        )
        if order_id is None:
            raise NotFoundError("退款单不存在")
        order = self._get_order_locked(order_id=int(order_id))
        if order is None:
            raise NotFoundError("销售订单不存在")
        self._assert_order_in_scope(order, ctx)

        refund = self._get_refund_locked(refund_id)
        if refund is None:
            raise NotFoundError("退款单不存在")

        if refund.status == RefundStatus.REJECTED.value:
            return refund.to_dict()
        if refund.status != RefundStatus.PENDING.value:
            raise BusinessError(f"退款单当前状态为 {refund.status}，不能驳回")

        # 驳回后释放第三方流水号的全局唯一占用（原值保留在审计日志），
        # 否则财务用同一外部流水号修正后重新提交会撞 uk_refund_company_third。
        original_third_party_no = refund.third_party_no
        now = _now_naive()
        refund.status = RefundStatus.REJECTED.value
        refund.reviewed_by = ctx.employee_id if ctx is not None else None
        refund.reviewed_at = now
        refund.review_remark = (reason or "").strip()[:255]
        refund.third_party_no = None
        IdempotencyService.release_auto_keys(
            biz_types=("order_refund", "order_adjustment"),
            biz_id=refund.id,
        )
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx is not None else None,
            module="finance",
            action="reject_refund",
            biz_id=refund.id,
            detail={
                "refund_no": refund.refund_no,
                "order_id": order.id,
                "refund_amount": str(refund.refund_amount),
                "reason": refund.review_remark,
                "original_third_party_no": original_third_party_no,
            },
        )
        db.session.commit()
        return refund.to_dict()

    _ADJUST_KIND_LABELS = {
        RefundKind.PRICE_DIFF.value: "差价/折让",
        RefundKind.COMPENSATION.value: "赔偿/补偿",
        RefundKind.BAD_DEBT.value: "坏账核销",
        RefundKind.OTHER.value: "应收调整",
    }

    @transactional
    def record_receivable_adjustment(
        self,
        *,
        payload: ReceivableAdjustmentSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        """非退货类应收贷项调整（P1-3 红冲/折让/坏账）。

        与现金退款的区别：不实际退钱，只冲减客户尚未支付的赊销应收，因此金额上限是
        “未收应收”而非“已收现金”；已收现部分的减免必须走现金退款。落为一条
        method=credit_memo 的 SUCCESS 退款，复用客户信用、账单重算与报表贷项聚合，
        不另建账单调整表，避免与订单实时应收口径双算。
        """
        order = self._get_order_locked(order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")
        self._assert_order_in_scope(order, ctx)
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能登记应收调整")

        kind_value = payload.adjust_kind.value
        label = self._ADJUST_KIND_LABELS.get(kind_value, "应收调整")
        expected_remark = f"【{label}】{payload.reason.strip()}"[:255]
        adj_fingerprint_payload = {
            "order_id": order.id,
            "return_id": None,
            "amount": payload.amount,
            "refund_method": CREDIT_MEMO_METHOD,
            "adjust_kind": kind_value,
            "third_party_no": "",
            "reason": payload.reason.strip(),
        }
        request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="order_adjustment",
            fingerprint_payload=adj_fingerprint_payload,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_id, is_explicit_idem = IdempotencyService.check_key(
                biz_type="order_adjustment",
                explicit_key=explicit_idem_key,
                conflict_label="应收调整",
            )
            if existing_id is not None:
                if not IdempotencyService.fingerprint_matches(
                    biz_type="order_adjustment",
                    effective_key=idem_key,
                    expected_fingerprint=request_fingerprint,
                ):
                    raise ConflictError(
                        f"应收调整幂等键「{idem_key}」已用于不同参数的请求，已拦截重复提交"
                    )
                existing = db.session.get(Refund, existing_id)
                if (
                    existing is not None
                    and existing.order_id == order.id
                    and existing.return_id is None
                    and Decimal(existing.refund_amount) == Decimal(payload.amount)
                    and (existing.refund_method or "").strip() == CREDIT_MEMO_METHOD
                    and (existing.refund_kind or "") == kind_value
                    and (existing.remark or "") == expected_remark
                ):
                    return existing.to_dict()
                raise ConflictError(f"应收调整幂等键「{idem_key}」已用于其他记录或参数不一致")
        else:
            idem_key, _, is_explicit_idem = IdempotencyService.check_key(
                biz_type="order_adjustment",
                explicit_key="",
                fingerprint_payload=adj_fingerprint_payload,
                conflict_label="应收调整",
            )

        amount = payload.amount
        # 申请时按未收赊销余额预检；若进入待审，审批通过时会在订单+退款行锁内用
        # _check_adjustment_limits 重新终校，防止待审期间收款/其他冲减改变可冲额度。
        limits = self._check_adjustment_limits(order=order, amount=amount)
        needs_approval = self._refund_needs_approval(amount, order_id=order.id)

        now = _now_naive()
        adjustment = Refund(
            refund_no=next_doc_no(prefix=DocPrefix.CREDIT_MEMO.value),
            order_id=order.id,
            return_id=None,
            refund_amount=amount,
            refund_method=CREDIT_MEMO_METHOD,
            # 达到审批阈值时先挂 PENDING，不冲应收/账单；审批通过时再写 refund_time 并入账。
            refund_time=None if needs_approval else now,
            status=(
                RefundStatus.PENDING.value
                if needs_approval
                else RefundStatus.SUCCESS.value
            ),
            refund_kind=kind_value,
            third_party_no="",
            remark=expected_remark,
            created_by=ctx.employee_id if ctx is not None else None,
            created_user_id=ctx.user_id if ctx is not None else None,
        )
        try:
            with db.session.begin_nested():
                db.session.add(adjustment)
                db.session.flush()
        except IntegrityError as exc:
            db.session.rollback()
            raise ConflictError("应收调整单号并发冲突或请求重复，请刷新后重试") from exc

        IdempotencyService.record_key(
            biz_type="order_adjustment",
            effective_key=idem_key,
            biz_id=adjustment.id,
            is_explicit=is_explicit_idem,
            conflict_label="应收调整幂等键",
            request_fingerprint=request_fingerprint,
        )

        operator_id = ctx.employee_id if ctx is not None else None
        if needs_approval:
            # 待审批：不冲应收、不重算账单、不推进订单状态，审批通过时在 approve_refund 入账。
            AuthService.record_audit(
                operator_id=operator_id,
                module="finance",
                action="apply_adjustment_pending",
                biz_id=adjustment.id,
                detail={
                    "adjustment_no": adjustment.refund_no,
                    "order_id": order.id,
                    "amount": str(amount),
                    "adjust_kind": kind_value,
                    "reason": payload.reason.strip(),
                    "note": "应收调整达到审批阈值，等待 finance:approve 审批",
                },
            )
        else:
            self._apply_refund_posting(
                order=order,
                sr_note=None,
                refund=adjustment,
                limits=limits,
                reduces_cash=False,
                operator_id=operator_id,
            )
            AuthService.record_audit(
                operator_id=operator_id,
                module="finance",
                action="receivable_adjustment",
                biz_id=adjustment.id,
                detail={
                    "adjustment_no": adjustment.refund_no,
                    "order_id": order.id,
                    "amount": str(amount),
                    "adjust_kind": kind_value,
                    "reason": payload.reason.strip(),
                },
            )
        db.session.commit()
        return adjustment.to_dict()

    def list_refunds(
        self, *, query: RefundQuerySchema, ctx: RequestContext | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(Refund).where()
        visible_order_ids = self._scoped_order_id_select(ctx)
        if visible_order_ids is not None:
            stmt = stmt.where(Refund.order_id.in_(visible_order_ids))
        if query.order_id is not None:
            stmt = stmt.where(Refund.order_id == query.order_id)
        if query.return_id is not None:
            stmt = stmt.where(Refund.return_id == query.return_id)
        if query.status:
            stmt = stmt.where(Refund.status == query.status)
        if getattr(query, "refund_kind", None):
            stmt = stmt.where(Refund.refund_kind == query.refund_kind.value)
        if query.keyword:
            stmt = stmt.where(Refund.refund_no.ilike(escape_like(query.keyword), escape="\\"))
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(Refund.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return self._enrich_order_refs([r.to_dict() for r in rows], include_return_no=True), total

    # --- Brush Order Costs (`brush_order_cost`) ---

    @transactional
    def record_brush_cost(
        self,
        *,
        payload: BrushCostCreateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_locked(order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")
        self._assert_order_in_scope(order, ctx)
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单禁止登记刷单费用")
        if order.statement_id is not None:
            raise BusinessError("该订单已纳入月结对账单，禁止事后标记为刷单")

        existing = db.session.scalars(
            select(BrushOrderCost).where(
                BrushOrderCost.order_id == order.id,
            )
        ).first()
        if existing is not None:
            raise BusinessError("该订单已录入过刷单费用，请勿重复提交")

        was_normal_active = (
            order.is_exclude_stat == 0
            and order.order_status != OrderStatus.CANCELLED.value
            and order.source_order_id is None
            and order.source_return_id is None
        )
        order.order_type = OrderType.BRUSH.value
        order.is_exclude_stat = 1
        if was_normal_active and order.customer_id is not None:
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == order.customer_id,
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
            operator_id=ctx.employee_id if ctx else None,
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
        self, *, query: BrushCostQuerySchema, ctx: RequestContext | None = None
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(BrushOrderCost).where()
        visible_order_ids = self._scoped_order_id_select(ctx)
        if visible_order_ids is not None:
            stmt = stmt.where(BrushOrderCost.order_id.in_(visible_order_ids))
        if query.shop_id is not None:
            stmt = stmt.where(BrushOrderCost.shop_id == query.shop_id)
        if query.pay_status is not None:
            stmt = stmt.where(BrushOrderCost.pay_status == query.pay_status)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(BrushOrderCost.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return self._enrich_order_refs([r.to_dict() for r in rows]), total

    @transactional
    def settle_brush_cost(
        self, *, cost_id: int, ctx: RequestContext | None = None
    ) -> dict[str, Any]:
        conds = (
            BrushOrderCost.id == cost_id,

        )
        stmt = (
            select(BrushOrderCost)
            .where(*conds)
            .execution_options(populate_existing=True)
        )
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
        if not self._is_company_scope(ctx):
            scope_order = db.session.get(OrderInfo, cost.order_id)
            if scope_order is None:
                raise PermissionDeniedError("无权操作该刷单费用记录")
            self._assert_order_in_scope(scope_order, ctx)
        if cost.pay_status == 1:
            return cost.to_dict()
        cost.pay_status = 1
        cost.settled_time = _now_naive()
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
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
        *,
        order_ids: list[int],
        exclude_cash_refund_ids: set[int] | None = None,
        cash_refund_cutoff: datetime | None = None,
    ) -> tuple[dict[int, Decimal], dict[int, Decimal], dict[int, Decimal]]:
        """Return (cash_paid_map, cash_refund_map, credit_memo_map) per order_id."""
        if not order_ids:
            return {}, {}, {}
        paid_map = {
            int(oid): Decimal(amt or Decimal("0.00"))
            for oid, amt in db.session.execute(
                select(OrderPayment.order_id, func.sum(OrderPayment.pay_amount))
                .where(
                    OrderPayment.order_id.in_(order_ids),
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
                .group_by(OrderPayment.order_id)
            ).all()
        }
        cash_refund_map: dict[int, Decimal] = {}
        credit_memo_map: dict[int, Decimal] = {}
        if exclude_cash_refund_ids is None and cash_refund_cutoff is None:
            for oid, method, amt in db.session.execute(
                select(Refund.order_id, Refund.refund_method, func.sum(Refund.refund_amount))
                .where(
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
        else:
            excluded = exclude_cash_refund_ids or set()
            for rid, oid, method, amt, rtime in db.session.execute(
                select(
                    Refund.id,
                    Refund.order_id,
                    Refund.refund_method,
                    Refund.refund_amount,
                    Refund.refund_time,
                ).where(
                    Refund.order_id.in_(order_ids),
                    Refund.status == RefundStatus.SUCCESS.value,
                )
            ).all():
                oid_i = int(oid)
                dec_amt = Decimal(amt or Decimal("0.00"))
                if (method or "").strip().lower() == CREDIT_MEMO_METHOD:
                    credit_memo_map[oid_i] = credit_memo_map.get(oid_i, Decimal("0.00")) + dec_amt
                else:
                    if int(rid) in excluded:
                        continue
                    if (
                        cash_refund_cutoff is not None
                        and rtime is not None
                        and rtime > cash_refund_cutoff
                    ):
                        continue
                    cash_refund_map[oid_i] = cash_refund_map.get(oid_i, Decimal("0.00")) + dec_amt
        return paid_map, cash_refund_map, credit_memo_map

    @classmethod
    def _order_money_maps(
        cls, *, order_ids: list[int]
    ) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
        paid_map, cash_refund_map, credit_memo_map = cls._order_cash_and_credit_maps(
            order_ids=order_ids
        )
        all_refund_map: dict[int, Decimal] = {}
        for oid in set(cash_refund_map.keys()) | set(credit_memo_map.keys()):
            all_refund_map[oid] = cash_refund_map.get(oid, Decimal("0.00")) + credit_memo_map.get(
                oid, Decimal("0.00")
            )
        return paid_map, all_refund_map

    def _enrich_statements(
        self, *, rows: list[MonthlyStatement]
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
                ).where(Customer.id.in_(cust_ids))
            ).all()
        }
        st_ids = [r.id for r in rows]
        live_unpaid_map: dict[int, Decimal] = {sid: Decimal("0.00") for sid in st_ids}
        if st_ids:
            linked_orders = list(
                db.session.scalars(
                    select(OrderInfo).where(
                        OrderInfo.statement_id.in_(st_ids),
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                        OrderInfo.order_status != OrderStatus.CANCELLED.value,
                    )
                ).all()
            )
            if linked_orders:
                pm, crm, cmm = self._order_cash_and_credit_maps(
                    order_ids=[o.id for o in linked_orders]
                )
                for lo in linked_orders:
                    sid = int(lo.statement_id or 0)
                    cash_r = crm.get(lo.id, Decimal("0.00"))
                    all_r = cash_r + cmm.get(lo.id, Decimal("0.00"))
                    rec = max(Decimal(lo.pay_amount or Decimal("0.00")) - all_r, Decimal("0.00"))
                    np = max(pm.get(lo.id, Decimal("0.00")) - cash_r, Decimal("0.00"))
                    live_unpaid_map[sid] = live_unpaid_map.get(sid, Decimal("0.00")) + max(
                        rec - np, Decimal("0.00")
                    )

        today = today_cn()
        result: list[dict[str, Any]] = []
        for r in rows:
            d = r.to_dict()
            cname, due_day, limit = cust_map.get(r.customer_id, ("", 15, Decimal("0.00")))
            unpaid = Decimal(r.unpaid_amount or Decimal("0.00"))
            live_unpaid = live_unpaid_map.get(r.id, unpaid).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            is_overdue = bool(
                r.status != StatementStatus.SETTLED.value
                and unpaid > Decimal("0.00")
                and r.due_date is not None
                and r.due_date < today
            )
            d["customer_name"] = cname
            d["monthly_due_day"] = due_day
            d["credit_limit"] = str(limit.quantize(Decimal("0.01")))
            d["live_unpaid_amount"] = str(live_unpaid)
            d["is_overdue"] = is_overdue
            d["overdue_days"] = (today - r.due_date).days if is_overdue and r.due_date else 0
            result.append(d)
        return result

    @transactional
    def generate_monthly_statements(
        self,
        *,
        payload: MonthlyStatementGenerateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        """Generate natural-month billing statements for unbilled monthly-credit orders."""
        self._assert_company_finance(ctx, "批量生成月结对账单")
        try:
            start_day, end_day = natural_month_bounds(payload.period)
        except ValueError as exc:
            raise BusinessError(str(exc)) from exc

        start_dt = datetime.combine(start_day, time.min)
        end_dt = datetime.combine(end_day, time.max)

        ord_conds = [
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.is_exclude_stat == 0,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
            OrderInfo.settlement_type == SettlementType.MONTHLY.value,
            OrderInfo.statement_id.is_(None),
            # 0 元单（纯赠样/赔偿）与售后补发单不产生应收，绝不进入月结账单
            OrderInfo.pay_amount > Decimal("0.00"),
            OrderInfo.source_order_id.is_(None),
            OrderInfo.source_return_id.is_(None),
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
                    Customer.id.in_(orders_by_cust.keys()),
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            order_ids=[o.id for o in orders]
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
                statement_no=next_doc_no(prefix=DocPrefix.STATEMENT.value),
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
                operator_id=ctx.employee_id if ctx else None,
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
            "statements": self._enrich_statements(rows=created_statements),
        }

    def list_monthly_statements(
        self, *, query: MonthlyStatementQuerySchema, ctx: RequestContext | None = None
    ) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
        self._assert_company_finance(ctx, "查看月结对账单")
        today = today_cn()
        base = select(MonthlyStatement).where(
            MonthlyStatement.deleted_at == DELETED_AT_ZERO,
        )

        # 维度筛选（账期/客户/账单号关键字）同时作用于列表与顶部 KPI。
        # 状态类筛选（status / overdue_only）只作用于列表：若叠加到 KPI，
        # 切到“已结清”或“仅逾期”页签时，顶部应收/逾期汇总卡会被二次过滤成 0。
        dim_stmt = base
        if query.period:
            dim_stmt = dim_stmt.where(MonthlyStatement.period == query.period)
        if query.customer_id is not None:
            dim_stmt = dim_stmt.where(MonthlyStatement.customer_id == query.customer_id)
        if query.keyword:
            like = escape_like(query.keyword)
            dim_stmt = dim_stmt.where(
                MonthlyStatement.statement_no.ilike(like, escape="\\")
                | MonthlyStatement.remark.ilike(like, escape="\\")
            )

        stmt = dim_stmt
        if query.status is not None:
            stmt = stmt.where(MonthlyStatement.status == query.status.value)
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

        # Summary KPI：跟随账期/客户/关键字维度，但固定按“未结清且有欠款”汇总，
        # 不跟随列表的 status / overdue_only 页签条件。
        all_open = list(
            db.session.scalars(
                dim_stmt.where(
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
        return self._enrich_statements(rows=rows), total, summary

    def get_monthly_statement_detail(
        self, *, statement_id: int, ctx: RequestContext | None = None
    ) -> dict[str, Any]:
        self._assert_company_finance(ctx, "查看月结账单详情")
        st = db.session.scalars(
            select(MonthlyStatement).where(
                MonthlyStatement.id == statement_id,
                MonthlyStatement.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if st is None:
            raise NotFoundError("月结账单不存在")

        orders = list(
            db.session.scalars(
                select(OrderInfo)
                .where(
                    OrderInfo.statement_id == st.id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                    OrderInfo.order_status != OrderStatus.CANCELLED.value,
                )
                .order_by(OrderInfo.created_at.asc(), OrderInfo.id.asc())
            ).all()
        )
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            order_ids=[o.id for o in orders]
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
        data = self._enrich_statements(rows=[st])[0]
        data["orders"] = order_rows
        return data

    @transactional
    def confirm_monthly_statement(
        self, *, statement_id: int, ctx: RequestContext | None = None
    ) -> dict[str, Any]:
        self._assert_company_finance(ctx, "确认月结对账单")
        st = self._get_statement_locked(statement_id=statement_id)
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
                operator_id=ctx.employee_id if ctx else None,
                module="finance",
                action="confirm_monthly_statement",
                biz_id=st.id,
                detail={"statement_no": st.statement_no, "status": st.status},
            )
            db.session.commit()
        return self._enrich_statements(rows=[st])[0]

    def _lock_orders_then_statement(
        self, *, statement_id: int
    ) -> tuple[list[OrderInfo], MonthlyStatement | None]:
        ord_lock_conds = (
            OrderInfo.statement_id == statement_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
        )
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(OrderInfo)
                .where(*ord_lock_conds)
                .values(updated_at=OrderInfo.updated_at)
                .execution_options(synchronize_session=False)
            )
        ord_stmt = (
            select(OrderInfo)
            .where(*ord_lock_conds)
            .order_by(OrderInfo.id.asc())
            .execution_options(populate_existing=True)
        )
        if db.engine.dialect.name != "sqlite":
            ord_stmt = ord_stmt.with_for_update()
        locked_orders = list(db.session.scalars(ord_stmt).all())
        st = self._get_statement_locked(statement_id=statement_id)
        return locked_orders, st

    @transactional
    def settle_monthly_statement(
        self,
        *,
        statement_id: int,
        payload: MonthlyStatementSettleSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        """Allocate a lump-sum monthly payment across statement orders in FIFO order."""
        self._assert_company_finance(ctx, "月结核销收款")
        locked_orders, st = self._lock_orders_then_statement(statement_id=statement_id)
        if st is None:
            raise NotFoundError("月结账单不存在")
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        tp_no = (payload.third_party_no or "").strip()
        # 同键不同体识别 + 自动指纹去重共用的请求摘要
        settle_fingerprint = {
            "statement_id": st.id,
            "pay_amount": payload.pay_amount,
            "pay_method": (payload.pay_method or "").strip(),
            "third_party_no": tp_no,
            "remark": (payload.remark or "").strip(),
        }
        request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="monthly_settle",
            fingerprint_payload=settle_fingerprint,
        )
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key:
            idem_key, existing_st_id, is_explicit_idem = IdempotencyService.check_key(
                biz_type="monthly_settle",
                explicit_key=explicit_idem_key,
                conflict_label="月结核销",
            )
            if existing_st_id is not None:
                # 显式键重放：同请求体返回首次核销结果（含分摊明细），而不是仅抛 409；
                # 同键不同体（指纹不一致）时 replay 返回 None，继续按冲突 409 处理。
                cached = IdempotencyService.replay_response(
                    biz_type="monthly_settle",
                    effective_key=idem_key,
                    expected_fingerprint=request_fingerprint,
                )
                if cached is not None:
                    return cached
                raise ConflictError(f"月结核销幂等键「{idem_key}」已处理，已拦截防重复核销")
        elif not tp_no:
            idem_key, _, is_explicit_idem = IdempotencyService.check_key(
                biz_type="monthly_settle",
                explicit_key="",
                fingerprint_payload=settle_fingerprint,
                conflict_label="月结核销",
            )
        if st.status == StatementStatus.DRAFT.value or st.confirmed_at is None:
            raise BusinessError("未确认对账的月结账单需先确认后再核销收款")
        if st.status == StatementStatus.SETTLED.value or Decimal(st.unpaid_amount) <= Decimal("0.00"):
            raise BusinessError("该月结账单已全部结清")

        pay_amt = Decimal(payload.pay_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if pay_amt > Decimal(st.unpaid_amount):
            raise BusinessError(
                f"本次收款金额 ({pay_amt:.2f}) 不能超过账单待收余额 ({Decimal(st.unpaid_amount):.2f})"
            )

        orders = sorted(
            locked_orders, key=lambda o: (o.created_at or datetime.min, o.id)
        )
        if tp_no:
            # 一次月结核销会分摊为多条收款：原始流水号共享存 settle_batch_no，
            # third_party_no 存唯一子流水号；同时拦截该号已被单笔收款占用的情况。
            dup_settle_pay = db.session.scalar(
                select(OrderPayment.id).where(
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                    or_(
                        OrderPayment.settle_batch_no == tp_no,
                        OrderPayment.third_party_no == tp_no,
                    ),
                )
            )
            if dup_settle_pay is not None:
                raise ConflictError(f"月结核销流水号「{tp_no}」已处理，已拦截防重复核销")
        paid_map, cash_refund_map, credit_memo_map = self._order_cash_and_credit_maps(
            order_ids=[o.id for o in orders]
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
        # 无外部流水号时生成内部核销批次号，便于账单与多条分摊收款勾稽
        settle_batch_no = tp_no or f"STL{st.id}-{now.strftime('%Y%m%d%H%M%S')}"
        alloc_index = 0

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
            alloc_index += 1
            # 同一外部流水号分摊到多张订单时必须子号唯一，避免撞 third_party_no 唯一约束
            child_third_no = f"{tp_no}-{alloc_index:03d}" if tp_no else None
            p = OrderPayment(
                pay_no=next_doc_no(prefix=DocPrefix.PAYMENT.value),
                order_id=o.id,
                pay_amount=take,
                pay_method=payload.pay_method,
                pay_time=now,
                status=PaymentRecordStatus.SUCCESS.value,
                third_party_no=child_third_no,
                settle_batch_no=settle_batch_no,
                remark=(
                    f"月结账单 {st.statement_no} 核销"
                    + (f"；{payload.remark.strip()}" if payload.remark.strip() else "")
                )[:255],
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
                    "third_party_no": child_third_no,
                    "fully_paid": (already + take >= receivable),
                }
            )

        IdempotencyService.record_key(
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
            operator_id=ctx.employee_id if ctx else None,
            module="finance",
            action="settle_monthly_statement",
            biz_id=st.id,
            detail={
                "statement_no": st.statement_no,
                "pay_amount": str(applied),
                "post_refund_offset": str(post_refund_offset),
                "pay_method": payload.pay_method,
                "third_party_no": payload.third_party_no,
                "settle_batch_no": settle_batch_no,
                "allocated_orders": len(allocations),
                "status": st.status,
            },
        )
        result = self._enrich_statements(rows=[st])[0]
        result["allocations"] = allocations
        try:
            IdempotencyService.save_response(
                biz_type="monthly_settle",
                effective_key=idem_key,
                response_data=result,
                request_fingerprint=request_fingerprint,
            )
            db.session.commit()
        except IntegrityError as exc:
            db.session.rollback()
            raise ConflictError("月结核销并发冲突或核销流水号重复，请刷新后重试") from exc
        return result
