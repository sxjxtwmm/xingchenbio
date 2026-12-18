"""Order repository aligned with `order_info`, `order_item`, `order_item_batch`, `refund`, `shop`."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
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
        """Compute net sales & gross profit per sales rep aligned 1:1 with dashboard KPI COGS."""
        if shop_ids is not None and not shop_ids:
            return []
        from app.services.report_service import compute_order_net_cogs_map

        ord_stmt = (
            select(
                OrderInfo.id,
                OrderInfo.employee_id,
                Employee.name.label("employee_name"),
                OrderInfo.pay_amount,
                OrderInfo.shipping_cost,
            )
            .outerjoin(Employee, Employee.id == OrderInfo.employee_id)
            .where(
                OrderInfo.company_id == company_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.is_exclude_stat == 0,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
        )
        if start_date is not None:
            ord_stmt = ord_stmt.where(OrderInfo.created_at >= datetime.combine(start_date, time.min))
        if end_date is not None:
            ord_stmt = ord_stmt.where(OrderInfo.created_at <= datetime.combine(end_date, time.max))
        if shop_id is not None:
            ord_stmt = ord_stmt.where(OrderInfo.shop_id == shop_id)
        if shop_ids is not None:
            ord_stmt = ord_stmt.where(OrderInfo.shop_id.in_(shop_ids))
        if employee_id is not None:
            ord_stmt = ord_stmt.where(OrderInfo.employee_id == employee_id)

        order_rows = db.session.execute(ord_stmt).all()
        if not order_rows:
            return []

        order_ids = [int(r[0]) for r in order_rows]
        refund_by_order = {
            int(oid): Decimal(amt or Decimal("0.00"))
            for oid, amt in db.session.execute(
                select(Refund.order_id, func.sum(Refund.refund_amount))
                .where(
                    Refund.company_id == company_id,
                    Refund.status == RefundStatus.SUCCESS.value,
                    Refund.order_id.in_(order_ids),
                )
                .group_by(Refund.order_id)
            ).all()
        }
        cogs_by_order = compute_order_net_cogs_map(company_id=company_id, order_ids=order_ids)

        emp_acc: dict[tuple[int | None, str | None], dict[str, Any]] = {}
        for oid, emp_id, emp_name, pay_amt, ship_amt in order_rows:
            key = (int(emp_id) if emp_id is not None else None, emp_name)
            bucket = emp_acc.get(key)
            if bucket is None:
                bucket = {
                    "employee_id": key[0],
                    "employee_name": key[1],
                    "order_count": 0,
                    "gross_amount": Decimal("0.00"),
                    "refund_amount": Decimal("0.00"),
                    "cost_amount": Decimal("0.00"),
                    "shipping_cost": Decimal("0.00"),
                }
                emp_acc[key] = bucket
            bucket["order_count"] += 1
            bucket["gross_amount"] += Decimal(pay_amt or Decimal("0.00"))
            bucket["refund_amount"] += refund_by_order.get(int(oid), Decimal("0.00"))
            bucket["cost_amount"] += cogs_by_order.get(int(oid), Decimal("0.00"))
            bucket["shipping_cost"] += Decimal(ship_amt or Decimal("0.00"))

        results: list[dict[str, Any]] = []
        for b in emp_acc.values():
            gross_amt = b["gross_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            refund_amt = b["refund_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            net_sales = (gross_amt - refund_amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cost_amt = b["cost_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            ship_amt = b["shipping_cost"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            gross_profit = (net_sales - cost_amt - ship_amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            snapshot_profit = (net_sales - cost_amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            results.append(
                {
                    "employee_id": b["employee_id"],
                    "employee_name": b["employee_name"],
                    "order_count": b["order_count"],
                    "gross_amount": gross_amt,
                    "refund_amount": refund_amt,
                    "net_sales_amount": net_sales,
                    "cost_amount": cost_amt,
                    "snapshot_cost_amount": cost_amt,
                    "shipping_cost": ship_amt,
                    "gross_profit": gross_profit,
                    "snapshot_profit": snapshot_profit,
                }
            )
        results.sort(key=lambda r: (r["net_sales_amount"], r["gross_profit"]), reverse=True)
        return results
