"""Finance service: full CRUD & settlement over order_payment, refund, brush_order_cost."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, update

from app.core.constants import (
    DELETED_AT_ZERO,
    DocPrefix,
    OrderPayStatus,
    OrderStatus,
    OrderType,
    PaymentRecordStatus,
    RefundStatus,
    ReturnStatus,
)
from app.core.exceptions import BusinessError, NotFoundError
from app.extensions import db
from app.models.finance import OrderPayment, Refund
from app.models.fulfillment import SalesReturnItem, SalesReturnNote
from app.models.order import BrushOrderCost, OrderInfo, OrderItem
from app.repositories.order_repo import OrderRepository
from app.schemas.order import (
    BrushCostCreateSchema,
    BrushCostQuerySchema,
    PaymentCreateSchema,
    PaymentQuerySchema,
    RefundCreateSchema,
    RefundQuerySchema,
)
from app.services.auth_service import AuthService
from app.utils.codegen import next_doc_no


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
        """Refundable ceiling for a sales return note: sum(return_qty × order-item unit price)."""
        value = db.session.scalar(
            select(
                func.coalesce(
                    func.sum(SalesReturnItem.return_qty * OrderItem.unit_price),
                    Decimal("0.00"),
                )
            )
            .join(OrderItem, OrderItem.id == SalesReturnItem.order_item_id)
            .where(
                SalesReturnItem.company_id == company_id,
                SalesReturnItem.return_id == return_id,
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
        )
        return Decimal(value or Decimal("0.00")).quantize(Decimal("0.01"))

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

        already_paid = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                    OrderPayment.company_id == company_id,
                    OrderPayment.order_id == order.id,
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))
        already_refunded = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.company_id == company_id,
                    Refund.order_id == order.id,
                    Refund.status == RefundStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        # 可收额度按"净收款"计算，退款后允许重新收款且不会超收
        net_paid_before = already_paid - already_refunded
        if order_payable > Decimal("0.00") and net_paid_before + payload.pay_amount > order_payable:
            remaining = max(order_payable - net_paid_before, Decimal("0.00"))
            raise BusinessError(
                f"累计净收款金额 ({net_paid_before + payload.pay_amount:.2f}) 不能超过订单应付金额 ({order_payable:.2f})，当前剩余可收 {remaining:.2f}"
            )

        now = datetime.now().replace(microsecond=0)
        payment = OrderPayment(
            company_id=company_id,
            pay_no=next_doc_no(company_id=company_id, prefix=DocPrefix.PAYMENT.value),
            order_id=order.id,
            pay_amount=payload.pay_amount,
            pay_method=payload.pay_method,
            pay_time=now,
            status=PaymentRecordStatus.SUCCESS.value,
            third_party_no=payload.third_party_no,
            remark=payload.remark,
        )
        db.session.add(payment)
        db.session.flush()

        net_paid_after = net_paid_before + payload.pay_amount
        if net_paid_after >= order_payable:
            order.pay_status = OrderPayStatus.PAID.value
            order.pay_time = now
        else:
            order.pay_status = OrderPayStatus.UNPAID.value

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
        order = self._get_order_locked(company_id=company_id, order_id=payload.order_id)
        if order is None:
            raise NotFoundError("销售订单不存在")

        sr_note: SalesReturnNote | None = None
        if payload.return_id is not None:
            sr_note = db.session.scalars(
                select(SalesReturnNote).where(
                    SalesReturnNote.id == payload.return_id,
                    SalesReturnNote.company_id == company_id,
                    SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if sr_note is None:
                raise NotFoundError("关联退货单不存在")
            if sr_note.order_id != order.id:
                raise BusinessError("关联退货单不属于当前销售订单")

        already_refunded = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.company_id == company_id,
                    Refund.order_id == order.id,
                    Refund.status == RefundStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        paid_total = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                    OrderPayment.company_id == company_id,
                    OrderPayment.order_id == order.id,
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))
        # 退款只能退"实际收到的钱"，不能用应付金额兜底，否则零收款订单也能凭空退款
        refundable = paid_total - already_refunded
        if payload.refund_amount > refundable:
            raise BusinessError(
                f"累计退款金额 ({already_refunded + payload.refund_amount:.2f}) 不能超过订单实收金额 "
                f"({paid_total:.2f})，当前剩余可退 {max(refundable, Decimal('0.00')):.2f}"
            )

        # Refunds linked to a return note must not exceed that note's refundable value,
        # and the note is only closed (REFUNDED) once it has been fully refunded.
        return_refunded_before = Decimal("0.00")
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
            if return_refundable > Decimal("0.00") and (
                return_refunded_before + payload.refund_amount > return_refundable
            ):
                raise BusinessError(
                    f"本次退款金额 ({payload.refund_amount:.2f}) 超过退货单可退金额，"
                    f"已退 {return_refunded_before:.2f}，可退上限 {return_refundable:.2f}"
                )

        now = datetime.now().replace(microsecond=0)
        refund = Refund(
            company_id=company_id,
            refund_no=next_doc_no(company_id=company_id, prefix=DocPrefix.REFUND.value),
            order_id=order.id,
            return_id=payload.return_id,
            refund_amount=payload.refund_amount,
            refund_method=payload.refund_method,
            refund_time=now,
            status=RefundStatus.SUCCESS.value,
            third_party_no=payload.third_party_no,
            remark=payload.remark,
        )
        db.session.add(refund)

        # 退款后按"净收款"回写订单付款状态，避免订单仍显示已付款而实际已全额退回
        net_paid = paid_total - (already_refunded + payload.refund_amount)
        if net_paid <= Decimal("0.00"):
            order.pay_status = OrderPayStatus.UNPAID.value
        elif order_payable > Decimal("0.00") and net_paid >= order_payable:
            order.pay_status = OrderPayStatus.PAID.value

        if sr_note is not None:
            return_refundable = self._return_note_refundable(
                company_id=company_id, return_id=sr_note.id
            )
            fully_refunded = (
                return_refundable > Decimal("0.00")
                and return_refunded_before + payload.refund_amount >= return_refundable
            )
            if fully_refunded:
                sr_note.status = ReturnStatus.REFUNDED.value

        db.session.flush()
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
        order = self.order_repo.get_by_id(payload.order_id, company_id=company_id)
        if order is None:
            raise NotFoundError("销售订单不存在")

        order.order_type = OrderType.BRUSH.value
        order.is_exclude_stat = 1

        total_cost = (
            payload.principal_amount + payload.commission_amount + payload.shipping_cost
        ).quantize(Decimal("0.01"))
        now = datetime.now().replace(microsecond=0)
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
        cost = db.session.scalars(
            select(BrushOrderCost).where(
                BrushOrderCost.id == cost_id,
                BrushOrderCost.company_id == company_id,
            )
        ).first()
        if cost is None:
            raise NotFoundError("刷单费用记录不存在")
        cost.pay_status = 1
        cost.settled_time = datetime.now().replace(microsecond=0)
        AuthService.record_audit(
            company_id=company_id,
            module="finance",
            action="settle_brush_cost",
            biz_id=cost.id,
            detail={"order_id": cost.order_id, "total_cost": str(cost.total_cost)},
        )
        db.session.commit()
        return cost.to_dict()
