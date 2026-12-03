"""Order repository aligned with `order_info`, `order_item`, `order_item_batch`, `refund`, `shop`."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO, OrderStatus, RefundStatus
from app.extensions import db
from app.models.finance import Refund
from app.models.order import OrderInfo, OrderItem, OrderItemBatch
from app.models.org import Employee, Shop
from app.repositories.base import BaseRepository


class OrderRepository(BaseRepository[OrderInfo]):
    """Cross-shop matrix & net sales performance aggregations over `order_info`."""

    def __init__(self) -> None:
        super().__init__(OrderInfo)

    def _refund_subquery(self, company_id: int):
        return (
            select(
                Refund.order_id.label("order_id"),
                func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00")).label(
                    "refund_amount"
                ),
            )
            .where(
                Refund.company_id == company_id,
                Refund.status == RefundStatus.SUCCESS.value,
            )
            .group_by(Refund.order_id)
            .subquery()
        )

    def _cogs_subquery(self, company_id: int):
        return (
            select(
                OrderItem.order_id.label("order_id"),
                func.coalesce(
                    func.sum(OrderItemBatch.quantity * OrderItemBatch.cost_price),
                    Decimal("0.00"),
                ).label("cost_amount"),
            )
            .join(OrderItem, OrderItem.id == OrderItemBatch.order_item_id)
            .where(
                OrderItemBatch.company_id == company_id,
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
            .group_by(OrderItem.order_id)
            .subquery()
        )

    def customer_cross_shop_matrix(
        self,
        *,
        company_id: int,
        customer_id: int,
        include_brush: bool = False,
    ) -> list[dict[str, Any]]:
        """Aggregate a customer's order count, GMV, refunded, and net amount per shop."""
        refund_sq = self._refund_subquery(company_id)

        stmt = (
            select(
                OrderInfo.shop_id,
                Shop.shop_name,
                Shop.platform,
                func.count(OrderInfo.id).label("order_count"),
                func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00")).label(
                    "gross_amount"
                ),
                func.coalesce(func.sum(refund_sq.c.refund_amount), Decimal("0.00")).label(
                    "refund_amount"
                ),
                func.coalesce(
                    func.sum(
                        OrderInfo.pay_amount - func.coalesce(refund_sq.c.refund_amount, Decimal("0.00"))
                    ),
                    Decimal("0.00"),
                ).label("net_amount"),
            )
            .join(Shop, Shop.id == OrderInfo.shop_id)
            .outerjoin(refund_sq, refund_sq.c.order_id == OrderInfo.id)
            .where(
                OrderInfo.company_id == company_id,
                OrderInfo.customer_id == customer_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
            .group_by(OrderInfo.shop_id, Shop.shop_name, Shop.platform)
        )
        if not include_brush:
            stmt = stmt.where(OrderInfo.is_exclude_stat == 0)
        return [dict(r) for r in db.session.execute(stmt).mappings().all()]

    def _snapshot_cost_subquery(self, company_id: int):
        return (
            select(
                OrderItem.order_id.label("order_id"),
                func.coalesce(
                    func.sum(OrderItem.quantity * OrderItem.cost_price_snapshot),
                    Decimal("0.00"),
                ).label("snapshot_cost_amount"),
            )
            .where(
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
            .group_by(OrderItem.order_id)
            .subquery()
        )

    def sales_net_performance(
        self,
        *,
        company_id: int,
        start_date: date | None = None,
        end_date: date | None = None,
        shop_id: int | None = None,
        shop_ids: list[int] | None = None,
        employee_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Compute net sales & gross profit per sales rep (actual batch COGS + snapshot cost)."""
        if shop_ids is not None and not shop_ids:
            return []
        refund_sq = self._refund_subquery(company_id)
        cogs_sq = self._cogs_subquery(company_id)
        snap_sq = self._snapshot_cost_subquery(company_id)

        refund_col = func.coalesce(refund_sq.c.refund_amount, Decimal("0.00"))
        cost_col = func.coalesce(cogs_sq.c.cost_amount, Decimal("0.00"))
        snap_cost_col = func.coalesce(snap_sq.c.snapshot_cost_amount, Decimal("0.00"))

        stmt = (
            select(
                OrderInfo.employee_id,
                Employee.name.label("employee_name"),
                func.count(OrderInfo.id).label("order_count"),
                func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00")).label(
                    "gross_amount"
                ),
                func.coalesce(func.sum(refund_col), Decimal("0.00")).label("refund_amount"),
                func.coalesce(func.sum(OrderInfo.pay_amount - refund_col), Decimal("0.00")).label(
                    "net_sales_amount"
                ),
                func.coalesce(func.sum(cost_col), Decimal("0.00")).label("cost_amount"),
                func.coalesce(func.sum(snap_cost_col), Decimal("0.00")).label(
                    "snapshot_cost_amount"
                ),
                func.coalesce(func.sum(OrderInfo.shipping_cost), Decimal("0.00")).label(
                    "shipping_cost"
                ),
                func.coalesce(
                    func.sum(OrderInfo.pay_amount - refund_col - cost_col - OrderInfo.shipping_cost),
                    Decimal("0.00"),
                ).label("gross_profit"),
                func.coalesce(
                    func.sum(OrderInfo.pay_amount - refund_col - snap_cost_col),
                    Decimal("0.00"),
                ).label("snapshot_profit"),
            )
            .outerjoin(Employee, Employee.id == OrderInfo.employee_id)
            .outerjoin(refund_sq, refund_sq.c.order_id == OrderInfo.id)
            .outerjoin(cogs_sq, cogs_sq.c.order_id == OrderInfo.id)
            .outerjoin(snap_sq, snap_sq.c.order_id == OrderInfo.id)
            .where(
                OrderInfo.company_id == company_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.is_exclude_stat == 0,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
            .group_by(OrderInfo.employee_id, Employee.name)
        )
        if start_date is not None:
            stmt = stmt.where(OrderInfo.created_at >= datetime.combine(start_date, time.min))
        if end_date is not None:
            stmt = stmt.where(OrderInfo.created_at <= datetime.combine(end_date, time.max))
        if shop_id is not None:
            stmt = stmt.where(OrderInfo.shop_id == shop_id)
        if shop_ids is not None:
            stmt = stmt.where(OrderInfo.shop_id.in_(shop_ids))
        if employee_id is not None:
            stmt = stmt.where(OrderInfo.employee_id == employee_id)
        return [dict(r) for r in db.session.execute(stmt).mappings().all()]
