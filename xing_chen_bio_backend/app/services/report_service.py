"""Executive BI, SKU velocity, and customer reconciliation statement report service."""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import desc, func, or_, select

from app.core.constants import (
    DELETED_AT_ZERO,
    OrderStatus,
    PaymentRecordStatus,
    QualityStatus,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SampleStatus,
)
from app.core.context import RequestContext
from app.core.exceptions import NotFoundError
from app.extensions import db
from app.models.finance import OrderPayment, Refund
from app.models.fulfillment import DeliveryItem, DeliveryNote, SalesReturnItem, SalesReturnNote, SampleOrder
from app.models.inventory import InventoryBatch
from app.models.order import BrushOrderCost, OrderInfo, OrderItem, OrderItemBatch
from app.models.org import LegalEntity, Shop
from app.models.partner import Customer
from app.models.product import Product, ProductSku
from app.services.auth_service import AuthService


_WEIGHT_TO_G: dict[str, Decimal] = {
    "mg": Decimal("0.001"),
    "毫克": Decimal("0.001"),
    "g": Decimal("1"),
    "克": Decimal("1"),
    "kg": Decimal("1000"),
    "千克": Decimal("1000"),
    "公斤": Decimal("1000"),
    "t": Decimal("1000000"),
    "吨": Decimal("1000000"),
}
_VOL_TO_ML: dict[str, Decimal] = {
    "ml": Decimal("1"),
    "毫升": Decimal("1"),
    "l": Decimal("1000"),
    "升": Decimal("1000"),
}


from app.utils.unit_util import sku_unit_scale_factor

def unit_scale_factor(
    from_unit: str | None,
    to_unit: str | None,
    *,
    base_unit: str | None = None,
    aux_unit: str | None = None,
    unit_conversion: Decimal | None = None,
) -> Decimal:
    """Return conversion multiplier from `from_unit` to `to_unit` (aux_unit + metric)."""
    return sku_unit_scale_factor(
        from_unit,
        to_unit,
        base_unit=base_unit or to_unit,
        aux_unit=aux_unit,
        unit_conversion=unit_conversion,
    )


def compute_order_net_cogs_map(
    *,
    company_id: int,
    order_ids: list[int] | None = None,
    order_ids_subq: Any | None = None,
) -> dict[int, Decimal]:
    """Compute net COGS per order_id: actual shipped batch cost first, snapshot estimate for unshipped.

    Accepts either an explicit `order_ids` list or a SQLAlchemy scalar subquery `order_ids_subq`
    to avoid materializing large ID lists into Python memory.
    """
    if order_ids_subq is None and not order_ids:
        return {}

    order_id_filter = (
        OrderItem.order_id.in_(order_ids_subq)
        if order_ids_subq is not None
        else OrderItem.order_id.in_(order_ids or [])
    )

    item_rows = db.session.execute(
        select(
            OrderItem.id,
            OrderItem.order_id,
            OrderItem.quantity,
            OrderItem.unit,
            OrderItem.cost_price_snapshot,
            ProductSku.base_unit,
            ProductSku.aux_unit,
            ProductSku.unit_conversion,
            OrderInfo.order_status,
        )
        .join(OrderInfo, OrderInfo.id == OrderItem.order_id)
        .outerjoin(ProductSku, ProductSku.id == OrderItem.sku_id)
        .where(
            OrderItem.company_id == company_id,
            OrderItem.deleted_at == DELETED_AT_ZERO,
            order_id_filter,
        )
    ).all()
    if not item_rows:
        return {int(oid): Decimal("0.00") for oid in (order_ids or [])}

    oi_ids = [int(r[0]) for r in item_rows]

    # 1. Actual shipped batch cost per order_item_id (FEFO batches + DROP_SHIP cost)
    actual_cost_by_oi: dict[int, Decimal] = {}
    shipped_oi_ids: set[int] = set()
    for oi_id, batch_cost in db.session.execute(
        select(
            OrderItemBatch.order_item_id,
            func.coalesce(
                func.sum(OrderItemBatch.quantity * OrderItemBatch.cost_price),
                Decimal("0.0000"),
            ),
        )
        .where(
            OrderItemBatch.company_id == company_id,
            OrderItemBatch.order_item_id.in_(oi_ids),
        )
        .group_by(OrderItemBatch.order_item_id)
    ).all():
        oid_key = int(oi_id)
        shipped_oi_ids.add(oid_key)
        actual_cost_by_oi[oid_key] = Decimal(batch_cost or Decimal("0.0000"))

    # 2. Fulfilled order_item quantity (for partial-shipment remaining snapshot estimation)
    fulfilled_by_oi: dict[int, Decimal] = {
        int(oi_id): Decimal(f_qty or Decimal("0.0000"))
        for oi_id, f_qty in db.session.execute(
            select(
                DeliveryItem.order_item_id,
                func.coalesce(
                    func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                    Decimal("0.0000"),
                ),
            )
            .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
            .where(
                DeliveryItem.company_id == company_id,
                DeliveryItem.order_item_id.in_(oi_ids),
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
            .group_by(DeliveryItem.order_item_id)
        ).all()
    }

    # 2b. Non-rejected REFUND_ONLY quantities (never shipped, so must not incur unshipped snapshot COGS)
    refund_only_by_oi: dict[int, Decimal] = {
        int(oi_id): Decimal(ro_qty or Decimal("0.0000"))
        for oi_id, ro_qty in db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0.0000")),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnItem.company_id == company_id,
                SalesReturnItem.order_item_id.in_(oi_ids),
                SalesReturnItem.return_type == ReturnType.REFUND_ONLY.value,
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status != ReturnStatus.REJECTED.value,
            )
            .group_by(SalesReturnItem.order_item_id)
        ).all()
    }

    gross_by_order: dict[int, Decimal] = {int(oid): Decimal("0.0000") for oid in (order_ids or [])}
    closed_ship_statuses = {OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value}
    for oi_id, oid, qty, item_unit, snap_cost, base_unit, aux_unit, unit_conv, order_status in item_rows:
        oi_i = int(oi_id)
        oid_i = int(oid)
        scale = unit_scale_factor(
            item_unit,
            base_unit,
            base_unit=base_unit,
            aux_unit=aux_unit,
            unit_conversion=unit_conv,
        )
        snap_dec = Decimal(snap_cost or Decimal("0.0000"))
        ord_qty = Decimal(qty or Decimal("0.0000"))
        ro_qty = refund_only_by_oi.get(oi_i, Decimal("0.0000"))

        if oi_i in shipped_oi_ids:
            line_cost = actual_cost_by_oi.get(oi_i, Decimal("0.0000"))
            # Partial shipment on an open order: estimate unshipped tail with snapshot cost
            if order_status not in closed_ship_statuses:
                fulfilled = fulfilled_by_oi.get(oi_i, Decimal("0.0000"))
                remaining = max(ord_qty - fulfilled - ro_qty, Decimal("0.0000"))
                if remaining > Decimal("0.0000"):
                    line_cost += remaining * scale * snap_dec
        elif order_status in closed_ship_statuses:
            # Closed order with an unshipped line: never left warehouse -> 0 COGS
            line_cost = Decimal("0.0000")
        else:
            effective_ord_qty = max(ord_qty - ro_qty, Decimal("0.0000"))
            line_cost = effective_ord_qty * scale * snap_dec

        gross_by_order[oid_i] = gross_by_order.get(oid_i, Decimal("0.0000")) + line_cost

    # 3. Deduct cost ONLY for physical GOOD_RESTOCK returns (prefer frozen OrderItemBatch shipment cost snapshot)
    shipped_batch_cost_map: dict[tuple[int, int], Decimal] = {}
    dropship_cost_by_oi: dict[int, Decimal] = {}
    for oi_id, b_id, weighted_cost in db.session.execute(
        select(
            OrderItemBatch.order_item_id,
            OrderItemBatch.batch_id,
            func.sum(OrderItemBatch.quantity * OrderItemBatch.cost_price)
            / func.nullif(func.sum(OrderItemBatch.quantity), 0),
        )
        .where(
            OrderItemBatch.company_id == company_id,
            OrderItemBatch.order_item_id.in_(oi_ids),
        )
        .group_by(OrderItemBatch.order_item_id, OrderItemBatch.batch_id)
    ).all():
        if weighted_cost is not None:
            if b_id is not None:
                shipped_batch_cost_map[(int(oi_id), int(b_id))] = Decimal(weighted_cost)
            else:
                dropship_cost_by_oi[int(oi_id)] = Decimal(weighted_cost)

    ret_rows = db.session.execute(
        select(
            SalesReturnNote.order_id,
            SalesReturnItem.order_item_id,
            SalesReturnItem.return_qty,
            SalesReturnItem.actual_qty,
            SalesReturnItem.batch_id,
            InventoryBatch.purchase_price,
            OrderItem.unit,
            OrderItem.cost_price_snapshot,
            ProductSku.base_unit,
            ProductSku.aux_unit,
            ProductSku.unit_conversion,
        )
        .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
        .join(OrderItem, OrderItem.id == SalesReturnItem.order_item_id)
        .outerjoin(InventoryBatch, InventoryBatch.id == SalesReturnItem.batch_id)
        .outerjoin(ProductSku, ProductSku.id == OrderItem.sku_id)
        .where(
            SalesReturnItem.company_id == company_id,
            SalesReturnNote.company_id == company_id,
            SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            SalesReturnNote.order_id.in_(order_ids_subq)
            if order_ids_subq is not None
            else SalesReturnNote.order_id.in_(order_ids or []),
            SalesReturnNote.status.in_([ReturnStatus.STORED.value, ReturnStatus.REFUNDED.value]),
            or_(
                SalesReturnItem.return_type == ReturnType.RETURN_AND_REFUND.value,
                SalesReturnItem.return_type.is_(None),
            ),
            SalesReturnItem.quality_status == QualityStatus.GOOD_RESTOCK.value,
        )
    ).all()

    returned_by_order: dict[int, Decimal] = {}
    for oid, oi_id, ret_qty, actual_qty, batch_id, batch_price, item_unit, snap_cost, base_unit, aux_unit, unit_conv in ret_rows:
        if batch_id is not None and actual_qty is not None and Decimal(actual_qty) > Decimal("0"):
            unit_ret_cost = shipped_batch_cost_map.get(
                (int(oi_id), int(batch_id)), Decimal(batch_price or Decimal("0.0000"))
            )
            ret_cost = Decimal(actual_qty) * unit_ret_cost
        else:
            scale = unit_scale_factor(
                item_unit,
                base_unit,
                base_unit=base_unit,
                aux_unit=aux_unit,
                unit_conversion=unit_conv,
            )
            fallback_unit_cost = dropship_cost_by_oi.get(
                int(oi_id), Decimal(snap_cost or Decimal("0"))
            )
            ret_cost = Decimal(ret_qty or Decimal("0")) * scale * fallback_unit_cost
        returned_by_order[int(oid)] = returned_by_order.get(int(oid), Decimal("0.0000")) + ret_cost

    result: dict[int, Decimal] = {}
    all_oids = {int(oid) for oid in (order_ids or [])} | set(gross_by_order.keys())
    for oid_i in all_oids:
        net = max(
            gross_by_order.get(oid_i, Decimal("0.0000")) - returned_by_order.get(oid_i, Decimal("0.0000")),
            Decimal("0.0000"),
        )
        result[oid_i] = net.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return result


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

        order_ids_subq = select(OrderInfo.id).where(*order_filters)

        agg = db.session.execute(
            select(
                func.count(OrderInfo.id).label("order_count"),
                func.coalesce(func.sum(OrderInfo.pay_amount), Decimal("0.00")).label("gmv"),
                func.coalesce(func.sum(OrderInfo.shipping_cost), Decimal("0.00")).label(
                    "shipping_cost"
                ),
            ).where(*order_filters)
        ).mappings().one()

        refunded = (
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.company_id == company_id,
                    Refund.status == RefundStatus.SUCCESS.value,
                    Refund.order_id.in_(order_ids_subq),
                )
            )
            if int(agg["order_count"] or 0) > 0
            else Decimal("0.00")
        ) or Decimal("0.00")

        # 按统一公制换算 + 仅冲减良品回库退货成本核算每笔订单净商品成本，
        # 保证「顶部汇总 = 各经营主体汇总之和 = 销售净业绩排行之和」。
        order_cogs_map = (
            compute_order_net_cogs_map(company_id=company_id, order_ids_subq=order_ids_subq)
            if int(agg["order_count"] or 0) > 0
            else {}
        )
        cogs = sum(order_cogs_map.values(), Decimal("0.00"))

        # Brush operational cost must follow the same date / shop / data-scope window as GMV,
        # and exclude soft-deleted orders.
        active_brush_orders = select(OrderInfo.id).where(
            OrderInfo.company_id == company_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
            OrderInfo.order_status != OrderStatus.CANCELLED.value,
        )
        brush_filters = [
            BrushOrderCost.company_id == company_id,
            BrushOrderCost.order_id.in_(active_brush_orders),
        ]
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

        gmv = Decimal(agg["gmv"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        shipping_cost = Decimal(agg["shipping_cost"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        refunded_dec = Decimal(refunded).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cogs_dec = Decimal(cogs).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        brush_dec = Decimal(brush_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        net_sales = (gmv - refunded_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        gross_profit = (net_sales - cogs_dec - shipping_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        net_profit_est = (gross_profit - brush_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        gross_margin = (
            (gross_profit / net_sales).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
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

        # 打样转化率必须与 GMV 使用同一时间/店铺/数据权限窗口，否则分子分母不同源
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
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope != "COMPANY":
            if ctx.data_scope == "SHOP":
                sample_filters.append(
                    SampleOrder.shop_id.in_(ctx.shop_ids)
                    if ctx.shop_ids
                    else SampleOrder.shop_id == -1
                )
            elif ctx.data_scope == "SELF":
                sample_filters.append(
                    SampleOrder.employee_id == ctx.employee_id
                    if ctx.employee_id is not None
                    else SampleOrder.id == -1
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

        # Per-legal-entity breakdown using the exact same per-order net COGS map, sorted by net_sales DESC
        has_orders = int(agg["order_count"] or 0) > 0
        refund_by_order = (
            {
                int(oid): Decimal(amt or Decimal("0.00"))
                for oid, amt in db.session.execute(
                    select(Refund.order_id, func.sum(Refund.refund_amount))
                    .where(
                        Refund.company_id == company_id,
                        Refund.status == RefundStatus.SUCCESS.value,
                        Refund.order_id.in_(order_ids_subq),
                    )
                    .group_by(Refund.order_id)
                ).all()
            }
            if has_orders
            else {}
        )
        order_ent_rows = (
            db.session.execute(
                select(
                    OrderInfo.id,
                    OrderInfo.shop_id,
                    OrderInfo.pay_amount,
                    OrderInfo.shipping_cost,
                    Shop.entity_id,
                    LegalEntity.entity_name,
                    LegalEntity.taxpayer_type,
                )
                .outerjoin(Shop, Shop.id == OrderInfo.shop_id)
                .outerjoin(LegalEntity, LegalEntity.id == Shop.entity_id)
                .where(*order_filters)
            ).all()
            if has_orders
            else []
        )

        ent_acc: dict[tuple[int | None, str, str], dict[str, Any]] = {}
        for oid, sid, pay_amt, ship_amt, ent_id, ent_name, tp_type in order_ent_rows:
            key = (
                int(ent_id) if ent_id is not None else None,
                str(ent_name or "未绑定主体"),
                str(tp_type or ""),
            )
            bucket = ent_acc.get(key)
            if bucket is None:
                bucket = {
                    "entity_id": key[0],
                    "entity_name": key[1],
                    "taxpayer_type": key[2],
                    "shops": set(),
                    "order_count": 0,
                    "gmv": Decimal("0.00"),
                    "refund_amount": Decimal("0.00"),
                    "cogs": Decimal("0.00"),
                    "shipping_cost": Decimal("0.00"),
                }
                ent_acc[key] = bucket
            if sid is not None:
                bucket["shops"].add(int(sid))
            bucket["order_count"] += 1
            bucket["gmv"] += Decimal(pay_amt or Decimal("0.00"))
            bucket["refund_amount"] += refund_by_order.get(int(oid), Decimal("0.00"))
            bucket["cogs"] += order_cogs_map.get(int(oid), Decimal("0.00"))
            bucket["shipping_cost"] += Decimal(ship_amt or Decimal("0.00"))

        entity_breakdown: list[dict[str, Any]] = []
        for b in ent_acc.values():
            e_gmv = b["gmv"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            e_ref = b["refund_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            e_cogs = b["cogs"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            e_ship = b["shipping_cost"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            e_net = (e_gmv - e_ref).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            e_gp = (e_net - e_cogs - e_ship).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            entity_breakdown.append(
                {
                    "entity_id": b["entity_id"],
                    "entity_name": b["entity_name"],
                    "taxpayer_type": b["taxpayer_type"],
                    "shop_count": len(b["shops"]),
                    "order_count": b["order_count"],
                    "gmv": e_gmv,
                    "refund_amount": e_ref,
                    "net_sales": e_net,
                    "cogs": e_cogs,
                    "shipping_cost": e_ship,
                    "gross_profit": e_gp,
                }
            )
        entity_breakdown.sort(key=lambda r: (r["net_sales"], r["gmv"]), reverse=True)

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
        stmt = (
            select(
                OrderItem.id.label("order_item_id"),
                OrderItem.order_id,
                OrderItem.sku_id,
                OrderItem.quantity,
                OrderItem.unit,
                OrderItem.total_price,
                OrderItem.cost_price_snapshot,
                ProductSku.sku_code,
                ProductSku.package_size,
                ProductSku.base_unit,
                ProductSku.aux_unit,
                ProductSku.unit_conversion,
                Product.product_name,
            )
            .join(OrderInfo, OrderInfo.id == OrderItem.order_id)
            .join(ProductSku, ProductSku.id == OrderItem.sku_id)
            .join(Product, Product.id == ProductSku.product_id)
            .where(
                OrderItem.company_id == company_id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
                OrderInfo.company_id == company_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.is_exclude_stat == 0,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
        )
        if start_date:
            stmt = stmt.where(OrderInfo.created_at >= datetime.combine(start_date, time.min))
        if end_date:
            stmt = stmt.where(OrderInfo.created_at <= datetime.combine(end_date, time.max))
        if filtered_shop_ids is not None:
            stmt = stmt.where(OrderInfo.shop_id.in_(filtered_shop_ids))
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SELF":
            stmt = stmt.where(OrderInfo.employee_id == ctx.employee_id)

        rows = db.session.execute(stmt).mappings().all()
        if not rows:
            return []

        oi_ids = [int(r["order_item_id"]) for r in rows]
        # 全部已入库/已退款实物退货均冲减净销量与净销售额；但仅良品回库(GOOD_RESTOCK)冲减商品成本
        all_phys_ret_qty_by_oi: dict[int, Decimal] = {}
        good_ret_qty_by_oi: dict[int, Decimal] = {}
        for oi_id, q_status, ret_qty in db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                SalesReturnItem.quality_status,
                func.sum(SalesReturnItem.return_qty),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnItem.company_id == company_id,
                SalesReturnItem.order_item_id.in_(oi_ids),
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status.in_([ReturnStatus.STORED.value, ReturnStatus.REFUNDED.value]),
                or_(
                    SalesReturnItem.return_type == ReturnType.RETURN_AND_REFUND.value,
                    SalesReturnItem.return_type.is_(None),
                ),
            )
            .group_by(SalesReturnItem.order_item_id, SalesReturnItem.quality_status)
        ).all():
            oi_i = int(oi_id)
            rq = Decimal(ret_qty or Decimal("0"))
            all_phys_ret_qty_by_oi[oi_i] = all_phys_ret_qty_by_oi.get(oi_i, Decimal("0")) + rq
            if int(q_status or 0) == QualityStatus.GOOD_RESTOCK.value:
                good_ret_qty_by_oi[oi_i] = good_ret_qty_by_oi.get(oi_i, Decimal("0")) + rq

        sku_acc: dict[int, dict[str, Any]] = {}
        for r in rows:
            sid = int(r["sku_id"])
            bucket = sku_acc.get(sid)
            if bucket is None:
                bucket = {
                    "sku_id": sid,
                    "sku_code": r["sku_code"],
                    "package_size": r["package_size"],
                    "base_unit": r["base_unit"] or "",
                    "product_name": r["product_name"],
                    "orders": set(),
                    "total_qty": Decimal("0.0000"),
                    "sales_amount": Decimal("0.00"),
                    "cost_amount": Decimal("0.00"),
                }
                sku_acc[sid] = bucket
            bucket["orders"].add(int(r["order_id"]))
            scale = unit_scale_factor(
                r["unit"],
                r["base_unit"],
                base_unit=r["base_unit"],
                aux_unit=r["aux_unit"],
                unit_conversion=r["unit_conversion"],
            )
            base_qty = (Decimal(r["quantity"] or Decimal("0")) * scale).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            all_ret_base_qty = (
                all_phys_ret_qty_by_oi.get(int(r["order_item_id"]), Decimal("0")) * scale
            ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            good_ret_base_qty = (
                good_ret_qty_by_oi.get(int(r["order_item_id"]), Decimal("0")) * scale
            ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            net_sales_qty = max(base_qty - all_ret_base_qty, Decimal("0.0000"))
            net_cost_qty = max(base_qty - good_ret_base_qty, Decimal("0.0000"))
            snap_cost = Decimal(r["cost_price_snapshot"] or Decimal("0"))
            gross_sales = Decimal(r["total_price"] or Decimal("0"))
            net_sales = (
                (gross_sales * net_sales_qty / base_qty).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if base_qty > Decimal("0")
                else Decimal("0.00")
            )
            bucket["total_qty"] += net_sales_qty
            bucket["sales_amount"] += net_sales
            bucket["cost_amount"] += net_cost_qty * snap_cost

        results: list[dict[str, Any]] = []
        for b in sku_acc.values():
            sales_amt = b["sales_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            cost_amt = b["cost_amount"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            results.append(
                {
                    "sku_id": b["sku_id"],
                    "sku_code": b["sku_code"],
                    "package_size": b["package_size"],
                    "base_unit": b["base_unit"],
                    "product_name": b["product_name"],
                    "order_count": len(b["orders"]),
                    "total_qty": b["total_qty"].quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    "sales_amount": sales_amt,
                    "cost_amount": cost_amt,
                    "gross_profit": (sales_amt - cost_amt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                }
            )
        results.sort(key=lambda x: (x["sales_amount"], x["total_qty"]), reverse=True)
        return results[:limit]

    def build_customer_statement_rows(
        self,
        *,
        company_id: int,
        customer_id: int,
        period: str | None = None,
        ctx: RequestContext | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        from app.utils.date_util import natural_month_bounds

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
        period_clean = (period or "").strip()
        if period_clean and period_clean.upper() != "ALL":
            start_day, end_day = natural_month_bounds(period_clean)
            order_stmt = order_stmt.where(
                OrderInfo.created_at >= datetime.combine(start_day, time.min),
                OrderInfo.created_at <= datetime.combine(end_day, time.max),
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
            order_amt = Decimal(o.pay_amount or Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            refund_amt = refund_map.get(o.id, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            receivable = max(order_amt - refund_amt, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            # 净已收 = 累计收款 - 累计退款（退款只能退实收款，避免先付后退导致未收变负数）
            net_paid = max(
                paid_map.get(o.id, Decimal("0.00")) - refund_amt, Decimal("0.00")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            unpaid = max(receivable - net_paid, Decimal("0.00")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            records.append(
                {
                    "order_no": o.order_no,
                    "order_date": o.created_at.date().isoformat() if o.created_at else "",
                    "order_amount": order_amt,
                    "refund_amount": refund_amt,
                    "receivable_amount": receivable,
                    "paid_amount": net_paid,
                    "unpaid_amount": unpaid,
                    "remark": o.remark or "",
                }
            )
        return customer.customer_name, records
