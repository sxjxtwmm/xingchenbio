"""Finance service: full CRUD & settlement over order_payment, refund, brush_order_cost."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select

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
from app.models.fulfillment import SalesReturnNote
from app.models.order import BrushOrderCost
from app.repositories.order_repo import OrderRepository
from app.schemas.order import (
    BrushCostCreateSchema,
    BrushCostQuerySchema,
    PaymentCreateSchema,
    PaymentQuerySchema,
    RefundCreateSchema,
    RefundQuerySchema,
)
from app.utils.codegen import generate_doc_no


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

    # --- Payments (`order_payment`) ---

    def record_payment(
        self,
        *,
        company_id: int,
        payload: PaymentCreateSchema,
    ) -> dict[str, Any]:
        order = self.order_repo.get_by_id(payload.order_id, company_id=company_id)
        if order is None:
            raise NotFoundError("销售订单不存在")

        now = datetime.now().replace(microsecond=0)
        payment = OrderPayment(
            company_id=company_id,
            pay_no=generate_doc_no(DocPrefix.PAYMENT.value),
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

        total_paid = db.session.scalar(
            select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                OrderPayment.company_id == company_id,
                OrderPayment.order_id == order.id,
                OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
            )
        )
        if Decimal(total_paid or Decimal("0.00")) >= Decimal(order.pay_amount):
            order.pay_status = OrderPayStatus.PAID.value
            order.pay_time = now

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
        order = self.order_repo.get_by_id(payload.order_id, company_id=company_id)
        if order is None:
            raise NotFoundError("销售订单不存在")

        now = datetime.now().replace(microsecond=0)
        refund = Refund(
            company_id=company_id,
            refund_no=generate_doc_no(DocPrefix.REFUND.value),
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

        if payload.return_id is not None:
            sr_note = db.session.scalars(
                select(SalesReturnNote).where(
                    SalesReturnNote.id == payload.return_id,
                    SalesReturnNote.company_id == company_id,
                    SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if sr_note is not None:
                sr_note.status = ReturnStatus.REFUNDED.value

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
        db.session.commit()
        return cost.to_dict()
