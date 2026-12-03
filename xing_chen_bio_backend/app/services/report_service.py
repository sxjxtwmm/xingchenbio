"""Executive BI, SKU velocity, and customer reconciliation statement report service."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, func, select

from app.core.constants import (
    DELETED_AT_ZERO,
    OrderStatus,
    PaymentRecordStatus,
    RefundStatus,
    ReturnStatus,
    SampleStatus,
)
from app.core.context import RequestContext
from app.core.exceptions import NotFoundError
from app.extensions import db
from app.models.finance import OrderPayment, Refund
from app.models.fulfillment import SalesReturnItem, SalesReturnNote, SampleOrder
from app.models.order import BrushOrderCost, OrderInfo, OrderItem, OrderItemBatch
from app.models.org import LegalEntity, Shop
from app.models.partner import Customer
from app.models.product import Product, ProductSku
from app.services.auth_service import AuthService


class ReportService:
    """Dashboard KPIs, SKU velocity rankings, and B2B reconciliation statements."""

    def _resolve_filtered_shop_ids(
        self,
        *,
        company_id: int,
        entity_id: int | None = None,
        taxpayer_type: str | None = None,
    ) -> list[int] | None:
        if entity_id is None and not taxpayer_type:
            return None
        stmt = select(Shop.id).where(
            Shop.company_id == company_id,
            Shop.deleted_at == DELETED_AT_ZERO,
        )
        if entity_id is not None:
            stmt = stmt.where(Shop.entity_id == entity_id)
        if taxpayer_type:
            ent_sq = select(LegalEntity.id).where(
                LegalEntity.company_id == company_id,
                LegalEntity.taxpayer_type == taxpayer_type,
                LegalEntity.deleted_at == DELETED_AT_ZERO,
            )
            stmt = stmt.where(Shop.entity_id.in_(ent_sq))
        return [int(sid) for sid in db.session.scalars(stmt).all()]

    def get_dashboard_summary(
        self,
        *,
        company_id: int,
        start_date: date | None = None,
        end_date: date | None = None,
        entity_id: int | None = None,
        taxpayer_type: str | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        filtered_shop_ids = self._resolve_filtered_shop_ids(
            company_id=company_id, entity_id=entity_id, taxpayer_type=taxpayer_type
        )
        order_filters = [
            OrderInfo.company_id == company_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.is_exclude_stat == 0,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
        ]
        if filtered_shop_ids is not None:
            order_filters.append(OrderInfo.shop_id.in_(filtered_shop_ids) if filtered_shop_ids else OrderInfo.id == -1)
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope != "COMPANY":
            if ctx.data_scope == "SHOP":
                order_filters.append(
                    OrderInfo.shop_id.in_(ctx.shop_ids) if ctx.shop_ids else OrderInfo.id == -1
                )
            elif ctx.data_scope == "SELF":
                order_filters.append(
                    OrderInfo.employee_id == ctx.employee_id
                    if ctx.employee_id is not None
                    else OrderInfo.id == -1
                )
        if start_date:
            order_filters.append(OrderInfo.created_at >= datetime.combine(start_date, time.min))
        if end_date:
            order_filters.append(OrderInfo.created_at <= datetime.combine(end_date, time.max))

        order_ids_sq = select(OrderInfo.id).where(*order_filters).subquery()

        agg = db.session.execute(
            select(
                func.count(OrderInfo.id).label("order_count"),
                func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00")).label("gmv"),
                func.coalesce(func.sum(OrderInfo.shipping_cost), Decimal("0.00")).label(
                    "shipping_cost"
                ),
            ).where(*order_filters)
        ).mappings().one()

        refunded = db.session.scalar(
            select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                Refund.company_id == company_id,
                Refund.status == RefundStatus.SUCCESS.value,
                Refund.order_id.in_(select(order_ids_sq.c.id)),
            )
        ) or Decimal("0.00")

        # 成本按订单成本快照核算，与"GMV 按订单创建"口径一致：不再依赖是否已发货，
        # 否则未发货订单毛利会被系统性高估；同时扣减已受理退货对应的成本。
        cogs_gross = db.session.scalar(
            select(
                func.coalesce(
                    func.sum(OrderItem.quantity * OrderItem.cost_price_snapshot),
                    Decimal("0.00"),
                )
            ).where(
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
                OrderItem.order_id.in_(select(order_ids_sq.c.id)),
            )
        ) or Decimal("0.00")

        cogs_returned = db.session.scalar(
            select(
                func.coalesce(
                    func.sum(SalesReturnItem.return_qty * OrderItem.cost_price_snapshot),
                    Decimal("0.00"),
                )
            )
            .join(OrderItem, OrderItem.id == SalesReturnItem.order_item_id)
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnItem.company_id == company_id,
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.order_id.in_(select(order_ids_sq.c.id)),
                SalesReturnNote.status.notin_(
                    [ReturnStatus.REJECTED.value, ReturnStatus.APPLY.value]
                ),
            )
        ) or Decimal("0.00")

        cogs = Decimal(cogs_gross) - Decimal(cogs_returned)

        # Brush operational cost must follow the same date / shop / data-scope window as GMV,
        # otherwise net_profit_est mixes an all-time, company-wide expense into a filtered result.
        brush_filters = [BrushOrderCost.company_id == company_id]
        if filtered_shop_ids is not None:
            brush_filters.append(
                BrushOrderCost.shop_id.in_(filtered_shop_ids)
                if filtered_shop_ids
                else BrushOrderCost.shop_id == -1
            )
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope != "COMPANY":
            if ctx.data_scope == "SHOP":
                brush_filters.append(
                    BrushOrderCost.shop_id.in_(ctx.shop_ids)
                    if ctx.shop_ids
                    else BrushOrderCost.shop_id == -1
                )
            elif ctx.data_scope == "SELF":
                if ctx.employee_id is None:
                    brush_filters.append(BrushOrderCost.shop_id == -1)
                else:
                    own_orders = select(OrderInfo.id).where(
                        OrderInfo.company_id == company_id,
                        OrderInfo.employee_id == ctx.employee_id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                    )
                    brush_filters.append(BrushOrderCost.order_id.in_(own_orders))
        if start_date:
            brush_filters.append(BrushOrderCost.created_at >= datetime.combine(start_date, time.min))
        if end_date:
            brush_filters.append(BrushOrderCost.created_at <= datetime.combine(end_date, time.max))

        brush_cost = db.session.scalar(
            select(
                func.coalesce(
                    func.sum(BrushOrderCost.commission_amount + BrushOrderCost.shipping_cost),
                    Decimal("0.00"),
                )
            ).where(*brush_filters)
        ) or Decimal("0.00")

        gmv = Decimal(agg["gmv"])
        shipping_cost = Decimal(agg["shipping_cost"])
        refunded_dec = Decimal(refunded)
        cogs_dec = Decimal(cogs).quantize(Decimal("0.01"))
        brush_dec = Decimal(brush_cost)

        net_sales = gmv - refunded_dec
        gross_profit = net_sales - cogs_dec - shipping_cost
        net_profit_est = gross_profit - brush_dec
        gross_margin = (
            (gross_profit / net_sales).quantize(Decimal("0.0001"))
            if net_sales > 0
            else Decimal("0.0000")
        )

        cust_counts = db.session.execute(
            select(OrderInfo.customer_id, func.count(OrderInfo.id).label("cnt"))
            .where(*order_filters, OrderInfo.customer_id.is_not(None))
            .group_by(OrderInfo.customer_id)
        ).all()
        active_customers = len(cust_counts)
        repurchase_customers = sum(1 for _, cnt in cust_counts if cnt >= 2)
        repurchase_rate = (
            round(repurchase_customers / active_customers, 4) if active_customers else 0.0
        )

        # 打样转化率必须与 GMV 使用同一时间/店铺窗口，否则分子分母不同源
        sample_filters = [
            SampleOrder.company_id == company_id,
            SampleOrder.deleted_at == DELETED_AT_ZERO,
            SampleOrder.status != SampleStatus.CANCELLED.value,
        ]
        if filtered_shop_ids is not None:
            sample_filters.append(
                SampleOrder.shop_id.in_(filtered_shop_ids)
                if filtered_shop_ids
                else SampleOrder.shop_id == -1
            )
        if start_date:
            sample_filters.append(
                SampleOrder.created_at >= datetime.combine(start_date, time.min)
            )
        if end_date:
            sample_filters.append(SampleOrder.created_at <= datetime.combine(end_date, time.max))

        sample_rows = db.session.execute(
            select(SampleOrder.id, SampleOrder.customer_id, SampleOrder.status).where(
                *sample_filters
            )
        ).all()
        total_samples = len(sample_rows)
        ordered_customer_ids = {cid for cid, _ in cust_counts}
        converted_samples = sum(1 for _, cid, _ in sample_rows if cid in ordered_customer_ids)
        sample_conversion_rate = (
            round(converted_samples / total_samples, 4) if total_samples else 0.0
        )

        # Per-legal-entity breakdown (so management can inspect each company / taxpayer_type)
        refund_sq = (
            select(
                Refund.order_id.label("order_id"),
                func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00")).label("refund_amount"),
            )
            .where(Refund.company_id == company_id, Refund.status == RefundStatus.SUCCESS.value)
            .group_by(Refund.order_id)
            .subquery()
        )
        cogs_sq = (
            select(
                OrderItem.order_id.label("order_id"),
                func.coalesce(
                    func.sum(OrderItem.quantity * OrderItem.cost_price_snapshot),
                    Decimal("0.00"),
                ).label("cogs"),
            )
            .where(
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
            .group_by(OrderItem.order_id)
            .subquery()
        )
        returned_cogs_sq = (
            select(
                SalesReturnNote.order_id.label("order_id"),
                func.coalesce(
                    func.sum(SalesReturnItem.return_qty * OrderItem.cost_price_snapshot),
                    Decimal("0.00"),
                ).label("returned_cogs"),
            )
            .join(SalesReturnItem, SalesReturnItem.return_id == SalesReturnNote.id)
            .join(OrderItem, OrderItem.id == SalesReturnItem.order_item_id)
            .where(
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status.notin_(
                    [ReturnStatus.REJECTED.value, ReturnStatus.APPLY.value]
                ),
            )
            .group_by(SalesReturnNote.order_id)
            .subquery()
        )
        ent_rows = db.session.execute(
            select(
                Shop.entity_id,
                LegalEntity.entity_name,
                LegalEntity.taxpayer_type,
                func.count(func.distinct(OrderInfo.shop_id)).label("shop_count"),
                func.count(OrderInfo.id).label("order_count"),
                func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00")).label("gmv"),
                func.coalesce(func.sum(refund_sq.c.refund_amount), Decimal("0.00")).label("refund_amount"),
                func.coalesce(func.sum(cogs_sq.c.cogs), Decimal("0.00")).label("cogs"),
                func.coalesce(
                    func.sum(returned_cogs_sq.c.returned_cogs), Decimal("0.00")
                ).label("returned_cogs"),
                func.coalesce(func.sum(OrderInfo.shipping_cost), Decimal("0.00")).label("shipping_cost"),
            )
            .join(Shop, Shop.id == OrderInfo.shop_id)
            .outerjoin(LegalEntity, LegalEntity.id == Shop.entity_id)
            .outerjoin(refund_sq, refund_sq.c.order_id == OrderInfo.id)
            .outerjoin(cogs_sq, cogs_sq.c.order_id == OrderInfo.id)
            .outerjoin(returned_cogs_sq, returned_cogs_sq.c.order_id == OrderInfo.id)
            .where(*order_filters)
            .group_by(Shop.entity_id, LegalEntity.entity_name, LegalEntity.taxpayer_type)
            .order_by(desc("gmv"))
        ).mappings().all()

        entity_breakdown: list[dict[str, Any]] = []
        for row in ent_rows:
            e_gmv = Decimal(row["gmv"] or Decimal("0.00"))
            e_ref = Decimal(row["refund_amount"] or Decimal("0.00"))
            e_cogs = (
                Decimal(row["cogs"] or Decimal("0.00"))
                - Decimal(row["returned_cogs"] or Decimal("0.00"))
            ).quantize(Decimal("0.01"))
            e_ship = Decimal(row["shipping_cost"] or Decimal("0.00"))
            e_net = e_gmv - e_ref
            e_gp = e_net - e_cogs - e_ship
            entity_breakdown.append(
                {
                    "entity_id": int(row["entity_id"]) if row["entity_id"] is not None else None,
                    "entity_name": str(row["entity_name"] or "未绑定主体"),
                    "taxpayer_type": str(row["taxpayer_type"] or ""),
                    "shop_count": int(row["shop_count"] or 0),
                    "order_count": int(row["order_count"] or 0),
                    "gmv": e_gmv,
                    "refund_amount": e_ref,
                    "net_sales": e_net,
                    "cogs": e_cogs,
                    "shipping_cost": e_ship,
                    "gross_profit": e_gp,
                }
            )

        return {
            "order_count": int(agg["order_count"]),
            "gmv": gmv,
            "refund_amount": refunded_dec,
            "net_sales": net_sales,
            "cogs": cogs_dec,
            "shipping_cost": shipping_cost,
            "gross_profit": gross_profit,
            "gross_margin": gross_margin,
            "brush_cost": brush_dec,
            "net_profit_est": net_profit_est,
            "active_customers": active_customers,
            "repurchase_customers": repurchase_customers,
            "repurchase_rate": repurchase_rate,
            "total_samples": total_samples,
            "converted_samples": converted_samples,
            "sample_conversion_rate": sample_conversion_rate,
            "entity_breakdown": entity_breakdown,
        }

    def get_sku_velocity(
        self,
        *,
        company_id: int,
        start_date: date | None = None,
        end_date: date | None = None,
        entity_id: int | None = None,
        taxpayer_type: str | None = None,
        limit: int = 50,
        ctx: RequestContext | None = None,
    ) -> list[dict[str, Any]]:
        """Rank SKUs by sales revenue, volume, and outbound batch cost."""
        filtered_shop_ids = self._resolve_filtered_shop_ids(
            company_id=company_id, entity_id=entity_id, taxpayer_type=taxpayer_type
        )
        if filtered_shop_ids is not None and not filtered_shop_ids:
            return []
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SHOP":
            allowed = set(ctx.shop_ids)
            if not allowed:
                return []
            filtered_shop_ids = (
                list(allowed)
                if filtered_shop_ids is None
                else [sid for sid in filtered_shop_ids if sid in allowed]
            )
            if not filtered_shop_ids:
                return []
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SELF" and ctx.employee_id is None:
            return []
        cost_sq = (
            select(
                OrderItemBatch.order_item_id.label("order_item_id"),
                func.coalesce(
                    func.sum(OrderItemBatch.quantity * OrderItemBatch.cost_price),
                    Decimal("0.00"),
                ).label("item_cost"),
            )
            .where(OrderItemBatch.company_id == company_id)
            .group_by(OrderItemBatch.order_item_id)
            .subquery()
        )

        stmt = (
            select(
                OrderItem.sku_id,
                ProductSku.sku_code,
                ProductSku.package_size,
                Product.product_name,
                func.count(func.distinct(OrderInfo.id)).label("order_count"),
                func.coalesce(func.sum(OrderItem.quantity), Decimal("0.0000")).label("total_qty"),
                func.coalesce(func.sum(OrderItem.total_price), Decimal("0.00")).label(
                    "sales_amount"
                ),
                func.coalesce(func.sum(cost_sq.c.item_cost), Decimal("0.00")).label("cost_amount"),
            )
            .join(OrderInfo, OrderInfo.id == OrderItem.order_id)
            .join(ProductSku, ProductSku.id == OrderItem.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .outerjoin(cost_sq, cost_sq.c.order_item_id == OrderItem.id)
            .where(
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
                OrderInfo.company_id == company_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.is_exclude_stat == 0,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
            .group_by(
                OrderItem.sku_id,
                ProductSku.sku_code,
                ProductSku.package_size,
                Product.product_name,
            )
            .order_by(desc("sales_amount"))
            .limit(limit)
        )
        if start_date:
            stmt = stmt.where(OrderInfo.created_at >= datetime.combine(start_date, time.min))
        if end_date:
            stmt = stmt.where(OrderInfo.created_at <= datetime.combine(end_date, time.max))
        if filtered_shop_ids is not None:
            stmt = stmt.where(OrderInfo.shop_id.in_(filtered_shop_ids))
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SELF":
            stmt = stmt.where(OrderInfo.employee_id == ctx.employee_id)

        results = []
        for row in db.session.execute(stmt).mappings().all():
            item = dict(row)
            item["gross_profit"] = (
                Decimal(item["sales_amount"]) - Decimal(item["cost_amount"])
            ).quantize(Decimal("0.01"))
            results.append(item)
        return results

    def build_customer_statement_rows(
        self,
        *,
        company_id: int,
        customer_id: int,
        ctx: RequestContext | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        customer = db.session.scalars(
            select(Customer).where(
                Customer.id == customer_id,
                Customer.company_id == company_id,
                Customer.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if customer is None:
            raise NotFoundError("客户不存在")

        order_stmt = select(OrderInfo).where(
            OrderInfo.company_id == company_id,
            OrderInfo.customer_id == customer_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.is_exclude_stat == 0,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
        )
        if ctx is not None:
            order_stmt = AuthService.apply_data_scope_filter(
                order_stmt,
                ctx=ctx,
                employee_col=OrderInfo.employee_id,
                shop_col=OrderInfo.shop_id,
            )
        orders = db.session.scalars(order_stmt.order_by(OrderInfo.created_at.asc())).all()

        order_ids = [o.id for o in orders]
        paid_map = (
            {
                r[0]: Decimal(r[1] or Decimal("0.00"))
                for r in db.session.execute(
                    select(OrderPayment.order_id, func.sum(OrderPayment.pay_amount))
                    .where(
                        OrderPayment.company_id == company_id,
                        OrderPayment.order_id.in_(order_ids),
                        OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                    )
                    .group_by(OrderPayment.order_id)
                ).all()
            }
            if order_ids
            else {}
        )
        refund_map = (
            {
                r[0]: Decimal(r[1] or Decimal("0.00"))
                for r in db.session.execute(
                    select(Refund.order_id, func.sum(Refund.refund_amount))
                    .where(
                        Refund.company_id == company_id,
                        Refund.order_id.in_(order_ids),
                        Refund.status == RefundStatus.SUCCESS.value,
                    )
                    .group_by(Refund.order_id)
                ).all()
            }
            if order_ids
            else {}
        )

        records: list[dict[str, Any]] = []
        for o in orders:
            receivable = Decimal(o.pay_amount) - refund_map.get(o.id, Decimal("0.00"))
            paid = paid_map.get(o.id, Decimal("0.00"))
            records.append(
                {
                    "order_no": o.order_no,
                    "order_date": o.created_at.date().isoformat() if o.created_at else "",
                    "receivable_amount": float(receivable),
                    "paid_amount": float(paid),
                    "unpaid_amount": float(receivable - paid),
                    "remark": o.remark or "",
                }
            )
        return customer.customer_name, records
