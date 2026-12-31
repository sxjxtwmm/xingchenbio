"""Order & fulfillment service: full CRUD, sales attribution, SELF/DROP_SHIP, returns, samples."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP
import logging
from typing import Any

from flask import current_app
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.constants import (
    CREDIT_MEMO_METHOD,
    DELETED_AT_ZERO,
    CustomerFollowStage,
    DataScope,
    DeliveryStatus,
    DeliveryType,
    DocPrefix,
    InboundType,
    InventoryRefType,
    LogisticsTransitState,
    OrderChannel,
    OrderItemType,
    OrderPayStatus,
    OrderStatus,
    OrderType,
    PaymentRecordStatus,
    PlatformType,
    QualityStatus,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SampleStatus,
    SettlementType,
    StatementStatus,
)
from app.core.context import RequestContext
from app.core.exceptions import (
    BusinessError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.core.permissions import SUPPLIER_SOURCE_VIEW_PERMS
from app.extensions import db
from app.models.base import _now_naive
from app.models.contract import Contract
from app.models.finance import MonthlyStatement, OrderPayment, Refund
from app.models.fulfillment import (
    DeliveryItem,
    DeliveryNote,
    SalesReturnDisposition,
    SalesReturnItem,
    SalesReturnNote,
    SampleItem,
    SampleOrder,
)
from app.models.inventory import InventoryBatch
from app.models.order import BrushOrderCost, OrderInfo, OrderItem, OrderItemBatch
from app.models.org import Employee, EmployeeShopCharge, LegalEntity, Shop, Warehouse
from app.models.partner import Customer, CustomerShopRel, Supplier
from app.models.product import Product, ProductSku
from app.repositories.order_repo import OrderRepository
from app.schemas.order import (
    DeliveryBatchCreateSchema,
    DeliveryCreateSchema,
    DeliveryQuerySchema,
    DeliveryTrackingUpdateSchema,
    OrderCreateSchema,
    OrderQuerySchema,
    OrderUpdateSchema,
    SalesReturnCreateSchema,
    SalesReturnQuerySchema,
    SalesReturnStatusUpdateSchema,
    SampleOrderCreateSchema,
    SampleQuerySchema,
    SampleStatusUpdateSchema,
)
from app.services.auth_service import AuthService
from app.services.cost_service import resolve_sku_current_cost
from app.services.idempotency_service import IdempotencyService
from app.services.inventory_service import InventoryService
from app.utils.codegen import next_doc_no, today_cn
from app.utils.date_util import calc_monthly_due_date, today_business
from app.utils.query_util import escape_like
from app.utils.tx_util import transactional
from app.utils.unit_util import (
    resolve_stock_deduct_qty,
    sku_unit_scale_factor,
    try_sku_unit_convert,
    try_sku_unit_scale_factor,
)

logger = logging.getLogger(__name__)


@dataclass
class ReturnBatchBalance:
    warehouse_id: int
    remaining_qty: Decimal = Decimal("0")  # Tracked in order_item unit
    stock_ratio: Decimal = Decimal("1")    # Physical batch base_unit per 1 order_item unit

    def take(self, quantity: Decimal) -> Decimal:
        taken = min(self.remaining_qty, quantity)
        self.remaining_qty -= taken
        return taken


def resolve_sales_attribution(
    *,
    explicit_employee_id: int | None,
    shop_charge_employee_id: int | None,
    operator_employee_id: int | None,
) -> tuple[int | None, str]:
    """Deterministic sales attribution priority aligned with `employee_shop_charge`."""
    if explicit_employee_id is not None:
        return explicit_employee_id, "explicit"
    if shop_charge_employee_id is not None:
        return shop_charge_employee_id, "employee_shop_charge"
    if operator_employee_id is not None:
        return operator_employee_id, "operator_fallback"
    return None, "unassigned"


class OrderService:
    """Sales orders, deliveries, returns, samples, and net sales performance."""

    _ORDER_READ_PERMS: frozenset[str] = frozenset(
        {
            "order:write",
            "order:assign",
            "fulfillment:ship",
            "fulfillment:return",
            "fulfillment:sample",
            "finance:read",
            "finance:write",
            "finance:approve",
            "report:read",
        }
    )

    def __init__(self) -> None:
        self.order_repo = OrderRepository()
        self.inventory_service = InventoryService()

    @classmethod
    def _assert_order_read_perm(cls, ctx: RequestContext | None) -> None:
        if ctx is None or ctx.is_super_admin:
            return
        if not any(ctx.has_permission(p) for p in cls._ORDER_READ_PERMS):
            raise PermissionDeniedError("当前角色无权查看销售订单")

    @staticmethod
    def _audit_order_items_summary(order_items: list[OrderItem]) -> list[dict[str, Any]]:
        return [
            {
                "order_item_id": int(oi.id),
                "sku_id": int(oi.sku_id),
                "line_type": str(oi.line_type or OrderItemType.NORMAL.value),
                "quantity": str(oi.quantity),
                "unit": str(oi.unit or ""),
            }
            for oi in order_items
        ]

    @staticmethod
    def _load_remaining_restock_stock(
        *, order_id: int, order_item_ids: list[int]
    ) -> tuple[dict[tuple[int, int], Decimal], dict[int, Decimal]]:
        if not order_item_ids:
            return {}, {}

        shipped_by_oi_batch: dict[tuple[int, int], Decimal] = defaultdict(lambda: Decimal("0.0000"))
        shipped_by_oi: dict[int, Decimal] = defaultdict(lambda: Decimal("0.0000"))
        for oi_id, batch_id, qty in db.session.execute(
            select(
                OrderItemBatch.order_item_id,
                OrderItemBatch.batch_id,
                func.coalesce(func.sum(OrderItemBatch.quantity), Decimal("0.0000")),
            )
            .outerjoin(DeliveryItem, DeliveryItem.id == OrderItemBatch.delivery_item_id)
            .outerjoin(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
            .where(
                OrderItemBatch.order_item_id.in_(order_item_ids),
                OrderItemBatch.batch_id.is_not(None),
                DeliveryItem.id.is_(None) | (DeliveryNote.deleted_at == DELETED_AT_ZERO),
            )
            .group_by(OrderItemBatch.order_item_id, OrderItemBatch.batch_id)
        ).all():
            q = Decimal(qty or Decimal("0.0000"))
            shipped_by_oi_batch[(int(oi_id), int(batch_id))] += q
            shipped_by_oi[int(oi_id)] += q

        restocked_by_oi_batch: dict[tuple[int, int], Decimal] = defaultdict(lambda: Decimal("0.0000"))
        restocked_by_oi: dict[int, Decimal] = defaultdict(lambda: Decimal("0.0000"))
        for oi_id, batch_id, qty in db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                SalesReturnItem.batch_id,
                func.coalesce(func.sum(SalesReturnItem.actual_qty), Decimal("0.0000")),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnNote.order_id == order_id,
                SalesReturnItem.order_item_id.in_(order_item_ids),
                SalesReturnItem.batch_id.is_not(None),
                SalesReturnItem.actual_qty > 0,
                (SalesReturnItem.return_type == ReturnType.RETURN_AND_REFUND.value)
                | SalesReturnItem.return_type.is_(None),
            )
            .group_by(SalesReturnItem.order_item_id, SalesReturnItem.batch_id)
        ).all():
            q = Decimal(qty or Decimal("0.0000"))
            restocked_by_oi_batch[(int(oi_id), int(batch_id))] += q
            restocked_by_oi[int(oi_id)] += q

        rem_by_oi_batch: dict[tuple[int, int], Decimal] = {}
        for key, shipped in shipped_by_oi_batch.items():
            rem_by_oi_batch[key] = max(
                shipped - restocked_by_oi_batch.get(key, Decimal("0.0000")),
                Decimal("0.0000"),
            ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

        rem_by_oi: dict[int, Decimal] = {}
        for oi_id, shipped in shipped_by_oi.items():
            rem_by_oi[oi_id] = max(
                shipped - restocked_by_oi.get(oi_id, Decimal("0.0000")),
                Decimal("0.0000"),
            ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

        return rem_by_oi_batch, rem_by_oi

    def _infer_sales_employee(
        self,
        *,
        shop_id: int,
        explicit_employee_id: int | None,
        operator_employee_id: int | None,
        ref_date: date | None = None,
    ) -> tuple[int | None, str]:
        check_date = ref_date or today_business()
        charge = db.session.scalars(
            select(EmployeeShopCharge)
            .where(
                EmployeeShopCharge.shop_id == shop_id,
                EmployeeShopCharge.is_valid == 1,
                EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
                EmployeeShopCharge.start_date <= check_date,
                (EmployeeShopCharge.end_date.is_(None))
                | (EmployeeShopCharge.end_date >= check_date),
            )
            .order_by(EmployeeShopCharge.start_date.desc(), EmployeeShopCharge.id.desc())
        ).first()
        return resolve_sales_attribution(
            explicit_employee_id=explicit_employee_id,
            shop_charge_employee_id=charge.employee_id if charge else None,
            operator_employee_id=operator_employee_id,
        )

    def _enrich_entity_names(
        self,
        *,
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Batch-populate shop_name, customer_name, employee_name onto dict rows."""
        if not rows:
            return rows

        shop_ids = {r["shop_id"] for r in rows if r.get("shop_id") is not None}
        customer_ids = {r["customer_id"] for r in rows if r.get("customer_id") is not None}
        employee_ids = {r["employee_id"] for r in rows if r.get("employee_id") is not None}
        contract_ids = {r["contract_id"] for r in rows if r.get("contract_id") is not None}

        shop_map: dict[int, tuple[str, int | None]] = {}
        if shop_ids:
            shop_map = {
                int(sid): (str(name or ""), int(eid) if eid is not None else None)
                for sid, name, eid in db.session.execute(
                    select(Shop.id, Shop.shop_name, Shop.entity_id).where(
                        Shop.id.in_(shop_ids)
                    )
                ).all()
            }

        entity_ids = {eid for _, eid in shop_map.values() if eid is not None}
        entity_map: dict[int, tuple[str, str]] = {}
        if entity_ids:
            entity_map = {
                int(eid): (str(ename or ""), str(ttype or ""))
                for eid, ename, ttype in db.session.execute(
                    select(LegalEntity.id, LegalEntity.entity_name, LegalEntity.taxpayer_type).where(
                        LegalEntity.id.in_(entity_ids)
                    )
                ).all()
            }

        customer_map: dict[int, str] = {}
        if customer_ids:
            customer_map = {
                int(cid): str(name)
                for cid, name in db.session.execute(
                    select(Customer.id, Customer.customer_name).where(
                        Customer.id.in_(customer_ids)
                    )
                ).all()
                if name
            }

        employee_map: dict[int, str] = {}
        if employee_ids:
            employee_map = {
                int(eid): str(name)
                for eid, name in db.session.execute(
                    select(Employee.id, Employee.name).where(
                        Employee.id.in_(employee_ids)
                    )
                ).all()
                if name
            }

        contract_map: dict[int, str] = {}
        if contract_ids:
            contract_map = {
                int(cid): str(cno)
                for cid, cno in db.session.execute(
                    select(Contract.id, Contract.contract_no).where(
                        Contract.id.in_(contract_ids)
                    )
                ).all()
                if cno
            }

        for r in rows:
            if "shop_id" in r:
                sid = r.get("shop_id")
                sname, eid = shop_map.get(sid, ("", None)) if sid is not None else ("", None)
                r["shop_name"] = sname
                r["entity_id"] = eid
                ename, ttype = entity_map.get(eid, ("", "")) if eid is not None else ("", "")
                r["entity_name"] = ename
                r["taxpayer_type"] = ttype
            if "customer_id" in r:
                r["customer_name"] = (
                    customer_map.get(r["customer_id"], "") if r.get("customer_id") is not None else ""
                )
            if "employee_id" in r:
                r["employee_name"] = (
                    employee_map.get(r["employee_id"], "") if r.get("employee_id") is not None else ""
                )
            if "contract_id" in r:
                r["contract_no"] = (
                    contract_map.get(r["contract_id"], "") if r.get("contract_id") is not None else ""
                )
        return rows

    @staticmethod
    def _fmt_qty(qty: Decimal | float | str) -> str:
        val = Decimal(str(qty))
        normalized = val.normalize()
        text = format(normalized, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    def _load_sku_meta(self, *, sku_ids: set[int]) -> dict[int, dict[str, Any]]:
        if not sku_ids:
            return {}
        rows = db.session.execute(
            select(
                ProductSku.id,
                ProductSku.sku_code,
                ProductSku.package_size,
                ProductSku.base_unit,
                ProductSku.aux_unit,
                ProductSku.unit_conversion,
                Product.product_name,
            )
            .outerjoin(Product, Product.id == ProductSku.product_id)
            .where(
                ProductSku.id.in_(sku_ids),
                )
        ).all()
        return {
            int(sid): {
                "sku_code": str(sku_code or ""),
                "package_size": str(package_size or ""),
                "base_unit": str(base_unit or ""),
                "aux_unit": str(aux_unit or ""),
                "unit_conversion": Decimal(unit_conversion) if unit_conversion is not None else Decimal("1.0000"),
                "product_name": str(product_name or ""),
            }
            for sid, sku_code, package_size, base_unit, aux_unit, unit_conversion, product_name in rows
        }

    def _enrich_deliveries(
        self,
        *,
        deliveries: list[DeliveryNote],
        ctx: RequestContext | None = None,
    ) -> list[dict[str, Any]]:
        """Attach order/entity names and full per-item shipment details (SKU, qty, batches, remark)."""
        if not deliveries:
            return []

        delivery_ids = [d.id for d in deliveries]
        order_ids = {d.order_id for d in deliveries}
        shop_ids = {d.shop_id for d in deliveries}
        warehouse_ids = {d.warehouse_id for d in deliveries if d.warehouse_id and d.warehouse_id > 0}
        supplier_ids = {d.supplier_id for d in deliveries if d.supplier_id is not None}

        order_rows = db.session.execute(
            select(OrderInfo.id, OrderInfo.order_no, OrderInfo.customer_id).where(
                OrderInfo.id.in_(order_ids)
            )
        ).all()
        order_map: dict[int, tuple[str, int | None]] = {
            int(oid): (str(ono or ""), int(cid) if cid is not None else None)
            for oid, ono, cid in order_rows
        }
        customer_ids = {cid for _, cid in order_map.values() if cid is not None}

        shop_map = {
            int(sid): str(name)
            for sid, name in db.session.execute(
                select(Shop.id, Shop.shop_name).where(
                    Shop.id.in_(shop_ids)
                )
            ).all()
            if name
        }
        customer_map = (
            {
                int(cid): str(name)
                for cid, name in db.session.execute(
                    select(Customer.id, Customer.customer_name).where(
                        Customer.id.in_(customer_ids)
                    )
                ).all()
                if name
            }
            if customer_ids
            else {}
        )
        warehouse_map = (
            {
                int(wid): str(name)
                for wid, name in db.session.execute(
                    select(Warehouse.id, Warehouse.warehouse_name).where(
                        Warehouse.id.in_(warehouse_ids)
                    )
                ).all()
                if name
            }
            if warehouse_ids
            else {}
        )
        supplier_map = (
            {
                int(sid): str(name)
                for sid, name in db.session.execute(
                    select(Supplier.id, Supplier.supplier_name).where(
                        Supplier.id.in_(supplier_ids)
                    )
                ).all()
                if name
            }
            if supplier_ids
            else {}
        )

        dn_items = list(
            db.session.scalars(
                select(DeliveryItem)
                .where(
                    DeliveryItem.delivery_id.in_(delivery_ids),
                )
                .order_by(DeliveryItem.id.asc())
            ).all()
        )
        order_item_ids = {it.order_item_id for it in dn_items}
        order_item_info_map: dict[int, tuple[int, Decimal, str, str, str]] = (
            {
                int(oi_id): (
                    int(sku_id),
                    Decimal(qty or Decimal("0")),
                    str(u or ""),
                    str(line_type or "NORMAL"),
                    str(line_reason or ""),
                )
                for oi_id, sku_id, qty, u, line_type, line_reason in db.session.execute(
                    select(
                        OrderItem.id,
                        OrderItem.sku_id,
                        OrderItem.quantity,
                        OrderItem.unit,
                        OrderItem.line_type,
                        OrderItem.line_reason,
                    ).where(OrderItem.id.in_(order_item_ids))
                ).all()
            }
            if order_item_ids
            else {}
        )
        all_sku_ids: set[int] = {info[0] for info in order_item_info_map.values()}
        for it in dn_items:
            if it.sku_id is not None:
                all_sku_ids.add(int(it.sku_id))
        sku_meta = self._load_sku_meta(sku_ids=all_sku_ids)

        dn_item_ids = [it.id for it in dn_items]
        alloc_by_di: dict[int, list[dict[str, Any]]] = defaultdict(list)
        if dn_item_ids:
            alloc_rows = db.session.execute(
                select(
                    OrderItemBatch.delivery_item_id,
                    OrderItemBatch.batch_id,
                    OrderItemBatch.quantity,
                    OrderItemBatch.cost_price,
                    InventoryBatch.batch_no,
                    InventoryBatch.expire_date,
                )
                .outerjoin(InventoryBatch, InventoryBatch.id == OrderItemBatch.batch_id)
                .where(
                    OrderItemBatch.delivery_item_id.in_(dn_item_ids),
                )
                .order_by(OrderItemBatch.id.asc())
            ).all()
            for di_id, batch_id, qty, cost_price, batch_no, expire_date in alloc_rows:
                if di_id is None:
                    continue
                alloc_by_di[int(di_id)].append(
                    {
                        "batch_id": int(batch_id) if batch_id is not None else None,
                        "batch_no": str(batch_no or ""),
                        "expire_date": expire_date.isoformat() if expire_date else None,
                        "quantity": qty,
                        "cost_price": cost_price,
                    }
                )

        items_by_dn: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for it in dn_items:
            oi_info = order_item_info_map.get(it.order_item_id)
            order_sku_id = oi_info[0] if oi_info else None
            actual_sku_id = int(it.sku_id) if it.sku_id is not None else order_sku_id
            meta = sku_meta.get(actual_sku_id or -1, {})
            order_meta = sku_meta.get(order_sku_id or -1, {})
            batches = alloc_by_di.get(it.id, [])
            item_dict = it.to_dict()
            item_dict["sku_id"] = actual_sku_id
            item_dict["sku_code"] = meta.get("sku_code", "")
            item_dict["product_name"] = meta.get("product_name", "")
            item_dict["package_size"] = meta.get("package_size", "")
            item_dict["base_unit"] = meta.get("base_unit", "")
            item_dict["unit"] = (it.unit or "").strip() or meta.get("base_unit", "")
            item_dict["order_sku_id"] = order_sku_id
            item_dict["order_sku_code"] = order_meta.get("sku_code", "")
            item_dict["order_product_name"] = order_meta.get("product_name", "")
            item_dict["order_package_size"] = order_meta.get("package_size", "")
            item_dict["order_item_quantity"] = str(oi_info[1]) if oi_info else None
            item_dict["order_item_unit"] = (oi_info[2] if oi_info else "") or order_meta.get("base_unit", "")
            # 随货赠品/样品/赔偿标识：发货拣货与快递核对时可直接展示
            item_dict["line_type"] = oi_info[3] if oi_info else "NORMAL"
            item_dict["line_reason"] = oi_info[4] if oi_info else ""
            item_dict["is_gift_line"] = bool(oi_info and oi_info[3] != OrderItemType.NORMAL.value)
            item_dict["is_substituted"] = bool(
                actual_sku_id is not None and order_sku_id is not None and actual_sku_id != order_sku_id
            )
            item_dict["batches"] = batches
            item_dict["batch_nos"] = ", ".join(b["batch_no"] for b in batches if b["batch_no"])
            item_dict["drop_ship_cost_price"] = (
                batches[0]["cost_price"] if batches and batches[0]["batch_id"] is None else None
            )
            items_by_dn[it.delivery_id].append(item_dict)

        can_view_supplier = False
        try:
            from flask import g, has_app_context, has_request_context

            effective_ctx = ctx
            if effective_ctx is None and (has_request_context() or has_app_context()):
                effective_ctx = getattr(g, "request_context", None)

            if effective_ctx is None:
                if not has_request_context():
                    can_view_supplier = True
            elif effective_ctx.is_super_admin:
                can_view_supplier = True
            elif effective_ctx.user_id is not None:
                can_view_supplier = any(
                    effective_ctx.has_permission(p) for p in SUPPLIER_SOURCE_VIEW_PERMS
                )
        except Exception:
            # fail-closed：权限判定异常时按不可见处理，避免上下文异常导致供应商身份泄露
            can_view_supplier = False

        from app.services.logistics_service import LogisticsService

        trace_map = LogisticsService.get_traces_map_for_deliveries(
            [
                (str(dn.logistics_company or ""), str(dn.tracking_no or "").strip())
                for dn in deliveries
                if str(dn.tracking_no or "").strip()
            ]
        )

        result: list[dict[str, Any]] = []
        for dn in deliveries:
            d = dn.to_dict()
            order_no, customer_id = order_map.get(dn.order_id, ("", None))
            d["order_no"] = order_no
            d["shop_name"] = shop_map.get(dn.shop_id, "")
            d["customer_id"] = customer_id
            d["customer_name"] = customer_map.get(customer_id, "") if customer_id is not None else ""
            d["warehouse_name"] = (
                warehouse_map.get(dn.warehouse_id, "") if dn.warehouse_id and dn.warehouse_id > 0 else ""
            )
            if can_view_supplier:
                d["supplier_name"] = (
                    supplier_map.get(dn.supplier_id, "") if dn.supplier_id is not None else ""
                )
            else:
                d["supplier_id"] = None
                d["supplier_name"] = ""
            trimmed_tracking = str(dn.tracking_no or "").strip()
            trace = (
                LogisticsService.lookup_trace_summary(
                    trace_map,
                    str(dn.logistics_company or ""),
                    trimmed_tracking,
                )
                if trimmed_tracking
                else None
            )
            transit_state = (
                trace["transit_state"]
                if trace is not None
                else LogisticsTransitState.UNKNOWN.value
            )
            d["transit_state"] = transit_state
            d["latest_route_context"] = (
                trace["latest_route_context"] if trace is not None else ""
            )
            d["latest_route_time"] = (
                trace["latest_route_time"] if trace is not None else None
            )
            d["is_terminal"] = bool(trace["is_terminal"]) if trace is not None else False
            d["needs_sign_confirm"] = bool(
                transit_state == LogisticsTransitState.SIGNED.value
                and str(dn.status or "") == DeliveryStatus.SHIPPED.value
            )
            d["last_queried_at"] = (
                trace["last_queried_at"] if trace is not None else None
            )
            d["trace_error"] = trace["trace_error"] if trace is not None else ""
            enriched_items = items_by_dn.get(dn.id, [])
            d["items"] = enriched_items
            d["item_count"] = len(enriched_items)
            summary_parts: list[str] = []
            line_tag_map = {
                OrderItemType.GIFT.value: "赠",
                OrderItemType.SAMPLE.value: "样",
                OrderItemType.COMP.value: "赔",
            }
            for item_d in enriched_items:
                label = item_d["product_name"] or item_d["sku_code"] or f"SKU#{item_d['sku_id']}"
                spec = f"({item_d['package_size']})" if item_d["package_size"] else ""
                unit = item_d["unit"] or item_d["base_unit"] or ""
                tag = line_tag_map.get(item_d.get("line_type"))
                tag_prefix = f"【{tag}】" if tag else ""
                summary_parts.append(
                    f"{tag_prefix}{label}{spec} × {self._fmt_qty(item_d['quantity'])}{unit}"
                )
            d["items_summary"] = "、".join(summary_parts)
            result.append(d)
        return result

    def _enrich_order_shipping_progress(
        self,
        *,
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not rows:
            return rows
        order_ids = [int(r["id"]) for r in rows]

        ordered_by_order: dict[int, Decimal] = {
            int(oid): Decimal(qty or Decimal("0"))
            for oid, qty in db.session.execute(
                select(OrderItem.order_id, func.sum(OrderItem.quantity))
                .where(
                    OrderItem.order_id.in_(order_ids),
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(OrderItem.order_id)
            ).all()
        }
        shipped_by_order: dict[int, Decimal] = {
            int(oid): Decimal(qty or Decimal("0"))
            for oid, qty in db.session.execute(
                select(
                    DeliveryNote.order_id,
                    func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                )
                .join(DeliveryItem, DeliveryItem.delivery_id == DeliveryNote.id)
                .where(
                    DeliveryNote.order_id.in_(order_ids),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryNote.order_id)
            ).all()
        }
        for oid, ro_qty in db.session.execute(
            select(
                SalesReturnNote.order_id,
                func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnNote.order_id.in_(order_ids),
                SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status != ReturnStatus.REJECTED.value,
            )
            .group_by(SalesReturnNote.order_id)
        ).all():
            shipped_by_order[int(oid)] = shipped_by_order.get(int(oid), Decimal("0")) + Decimal(
                ro_qty or Decimal("0")
            )
        count_by_order: dict[int, int] = defaultdict(int)
        signed_count_by_order: dict[int, int] = defaultdict(int)
        tracking_nos_by_order: dict[int, list[str]] = defaultdict(list)
        seen_tracking_by_order: dict[int, set[str]] = defaultdict(set)
        tracking_items_by_order: dict[int, list[dict[str, Any]]] = defaultdict(list)
        dn_rows = db.session.execute(
            select(
                DeliveryNote.id,
                DeliveryNote.order_id,
                DeliveryNote.delivery_no,
                DeliveryNote.logistics_company,
                DeliveryNote.tracking_no,
                DeliveryNote.status,
            )
            .where(
                DeliveryNote.order_id.in_(order_ids),
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(DeliveryNote.id.asc())
        ).all()

        from app.services.logistics_service import LogisticsService

        trace_map = LogisticsService.get_traces_map_for_deliveries(
            [
                (str(logistics_company or ""), str(tracking_no or "").strip())
                for _dn_id, _oid, _dno, logistics_company, tracking_no, _st in dn_rows
                if str(tracking_no or "").strip()
            ]
        )

        for delivery_id, oid, delivery_no, logistics_company, tracking_no, status in dn_rows:
            order_id = int(oid)
            count_by_order[order_id] += 1
            status_val = str(status or "")
            if status_val == DeliveryStatus.SIGNED.value:
                signed_count_by_order[order_id] += 1
            trimmed_tracking = str(tracking_no or "").strip()
            if trimmed_tracking:
                if trimmed_tracking not in seen_tracking_by_order[order_id]:
                    seen_tracking_by_order[order_id].add(trimmed_tracking)
                    tracking_nos_by_order[order_id].append(trimmed_tracking)
                company_str = str(logistics_company or "").strip()
                trace = LogisticsService.lookup_trace_summary(
                    trace_map, company_str, trimmed_tracking
                )
                transit_state = (
                    trace["transit_state"]
                    if trace is not None
                    else LogisticsTransitState.UNKNOWN.value
                )
                tracking_items_by_order[order_id].append(
                    {
                        "delivery_id": int(delivery_id),
                        "delivery_no": str(delivery_no or ""),
                        "logistics_company": company_str,
                        "tracking_no": trimmed_tracking,
                        "status": status_val,
                        "transit_state": transit_state,
                        "latest_route_context": (
                            trace["latest_route_context"] if trace is not None else ""
                        ),
                        "latest_route_time": (
                            trace["latest_route_time"] if trace is not None else None
                        ),
                        "is_terminal": bool(trace["is_terminal"]) if trace is not None else False,
                        "needs_sign_confirm": bool(
                            transit_state == LogisticsTransitState.SIGNED.value
                            and status_val == DeliveryStatus.SHIPPED.value
                        ),
                    }
                )

        for r in rows:
            oid = int(r["id"])
            delivery_count = count_by_order.get(oid, 0)
            signed_count = signed_count_by_order.get(oid, 0)
            ordered_qty = ordered_by_order.get(oid, Decimal("0"))
            shipped_qty = shipped_by_order.get(oid, Decimal("0"))
            r["delivery_count"] = delivery_count
            r["signed_delivery_count"] = signed_count
            r["tracking_nos"] = tracking_nos_by_order.get(oid, [])
            r["tracking_items"] = tracking_items_by_order.get(oid, [])
            if delivery_count > 0 and signed_count >= delivery_count:
                r["sign_progress"] = "ALL_SIGNED"
            elif signed_count > 0:
                r["sign_progress"] = "PARTIAL_SIGNED"
            else:
                r["sign_progress"] = "UNSIGNED"
            if r.get("order_status") in {OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value} or (
                ordered_qty > 0 and shipped_qty >= ordered_qty
            ):
                r["ship_progress"] = "FULL"
            elif delivery_count > 0 or shipped_qty > 0:
                r["ship_progress"] = "PARTIAL"
            else:
                r["ship_progress"] = "UNSHIPPED"
        return rows

    # --- Sales Orders ---

    def create_order(
        self,
        *,
        payload: OrderCreateSchema,
        operator_employee_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        shop = db.session.scalars(
            select(Shop).where(
                Shop.id == payload.shop_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if shop is None:
            raise NotFoundError("来源店铺不存在")
        if int(shop.status if shop.status is not None else 1) != 1:
            raise BusinessError("来源店铺已停用，禁止创建销售订单")

        if ctx is not None and not ctx.is_super_admin:
            if ctx.data_scope == DataScope.SHOP.value and payload.shop_id not in ctx.shop_ids:
                raise PermissionDeniedError("无权在非负责店铺创建销售订单")
            if ctx.data_scope == DataScope.SELF.value:
                if ctx.shop_ids and int(payload.shop_id) not in set(ctx.shop_ids):
                    raise PermissionDeniedError("无权在非本人负责店铺创建订单")
                if (
                    payload.employee_id is not None
                    and payload.employee_id != ctx.employee_id
                ):
                    raise PermissionDeniedError("销售员不能冒名替其他员工创建销售订单")

        is_brush_requested = (
            payload.order_type == OrderType.BRUSH
            or int(payload.is_exclude_stat or 0) == 1
        )
        if is_brush_requested and not (
            ctx is None or ctx.is_super_admin or ctx.has_permission("finance:write")
        ):
            raise PermissionDeniedError("仅管理员或财务（finance:write）可创建刷单或不计入统计的订单")

        order_fingerprint = payload.model_dump(mode="json")
        order_fingerprint.pop("idempotency_key", None)
        request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="sales_order_create",
            fingerprint_payload=order_fingerprint,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key, existing_order_id, is_explicit_idem = IdempotencyService.check_key(
            biz_type="sales_order_create",
            explicit_key=explicit_idem_key,
            fingerprint_payload=order_fingerprint,
            conflict_label="销售下单",
        )
        if existing_order_id is not None:
            if not IdempotencyService.fingerprint_matches(
                biz_type="sales_order_create",
                effective_key=idem_key,
                expected_fingerprint=request_fingerprint,
            ):
                raise ConflictError(
                    f"销售下单幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                )
            replay_order = self.get_order_detail(
                order_id=int(existing_order_id),
                ctx=ctx,
            )
            replay_order["idempotent_replay"] = True
            return replay_order

        platform_order_no = (payload.platform_order_no or "").strip()
        channel = payload.order_channel or (
            OrderChannel.OFFLINE
            if shop.platform == PlatformType.OFFLINE.value
            else OrderChannel.ONLINE
        )
        if channel == OrderChannel.ONLINE:
            if not platform_order_no:
                raise ValidationError("线上订单必须填写线上订单号")
            dup = db.session.scalars(
                select(OrderInfo).where(
                    OrderInfo.order_no == platform_order_no,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if dup is not None:
                raise ConflictError(f"线上订单号「{platform_order_no}」已存在，请勿重复录单")

        customer = db.session.scalars(
            select(Customer).where(
                Customer.id == payload.customer_id,
                Customer.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if customer is None:
            raise NotFoundError("客户不存在")
        if int(customer.status if customer.status is not None else 1) != 1:
            raise BusinessError("该客户已停用，禁止创建销售订单")
        from app.services.customer_service import CustomerService

        CustomerService._assert_customer_owned(customer=customer, ctx=ctx, action_label="下单")

        # 售后 0 元补发单：必须关联原单/退货单，且整单只能是 COMP 行，防止借补发夹带
        # 免费正常商品。补发属售后履约、不新增应收，故豁免月结授信/逾期下单拦截。
        is_after_sale_reissue = (
            payload.source_order_id is not None or payload.source_return_id is not None
        )
        resolved_source_order_id = payload.source_order_id
        reissue_meta: dict[str, Any] = {}
        has_any_comp_line = any(
            it.line_type == OrderItemType.COMP for it in payload.items
        )
        is_all_free_lines = bool(payload.items) and all(
            it.line_type != OrderItemType.NORMAL for it in payload.items
        )
        if has_any_comp_line and is_all_free_lines and not is_after_sale_reissue:
            raise BusinessError(
                "包含赔偿/补发行(COMP)的 0 元补发单必须关联原销售单(source_order_id)"
                "或退货单(source_return_id)，不允许无原单直接创建"
            )
        if is_after_sale_reissue:
            if any(it.line_type != OrderItemType.COMP for it in payload.items):
                raise BusinessError(
                    "售后补发单明细必须全部为赔偿/补发行(COMP)；"
                    "如需向客户收费，请另开普通销售订单"
                )

            source_return = None
            if payload.source_return_id is not None:
                source_return = db.session.scalars(
                    select(SalesReturnNote).where(
                        SalesReturnNote.id == payload.source_return_id,
                        SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if source_return is None:
                    raise NotFoundError(f"关联退货单 #{payload.source_return_id} 不存在")
                if int(source_return.customer_id) != int(customer.id):
                    raise BusinessError("退货单客户与补发单客户不一致")
                if source_return.status == ReturnStatus.REJECTED.value:
                    raise BusinessError("已驳回的退货单不能作为补发依据")
                if resolved_source_order_id is None:
                    resolved_source_order_id = int(source_return.order_id)
                elif int(source_return.order_id) != int(resolved_source_order_id):
                    raise BusinessError("退货单与关联原订单不匹配")

            if resolved_source_order_id is not None:
                source_order = db.session.scalars(
                    select(OrderInfo).where(
                        OrderInfo.id == resolved_source_order_id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if source_order is None:
                    raise NotFoundError(f"关联原订单 #{resolved_source_order_id} 不存在")
                if (
                    source_order.customer_id is not None
                    and int(source_order.customer_id) != int(customer.id)
                ):
                    raise BusinessError("原订单客户与补发单客户不一致")
                if source_order.order_status == OrderStatus.CANCELLED.value:
                    raise BusinessError("已取消的原订单不能作为补发依据")
                if (
                    source_order.source_order_id is not None
                    or source_order.source_return_id is not None
                ):
                    raise BusinessError("售后补发单不能再次作为补发依据，请关联原始成交订单")
                if (
                    int(source_order.is_exclude_stat or 0) == 1
                    or source_order.order_type == OrderType.BRUSH.value
                ):
                    raise BusinessError("刷单/统计排除的原订单不能作为补发依据")
                if ctx is not None:
                    AuthService.assert_record_in_scope(
                        ctx=ctx,
                        employee_id=source_order.employee_id,
                        shop_id=source_order.shop_id,
                    )

            # 同退货单历史补发情况仅作审计留痕与软预警：赔偿可能多于原退货量，
            # 本期不设硬上限，跑一段后再定阈值（与赠品/赔偿行口径一致）。
            existing_count = 0
            existing_qty = Decimal("0")
            if payload.source_return_id is not None:
                existing_count, existing_qty = db.session.execute(
                    select(
                        func.count(func.distinct(OrderInfo.id)),
                        func.coalesce(func.sum(OrderItem.quantity), 0),
                    )
                    .join(OrderItem, OrderItem.order_id == OrderInfo.id)
                    .where(
                        OrderInfo.source_return_id == payload.source_return_id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                        OrderInfo.order_status != OrderStatus.CANCELLED.value,
                        OrderItem.deleted_at == DELETED_AT_ZERO,
                        OrderItem.line_type == OrderItemType.COMP.value,
                    )
                ).one()
            reissue_meta = {
                "source_order_id": resolved_source_order_id,
                "source_return_id": payload.source_return_id,
                "existing_reissue_order_count": int(existing_count or 0),
                "existing_reissue_qty": str(Decimal(existing_qty or 0)),
                "request_qty": str(
                    sum((Decimal(it.quantity) for it in payload.items), Decimal("0"))
                ),
            }

        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SELF":
            if (
                payload.employee_id is not None
                and ctx.employee_id is not None
                and payload.employee_id != ctx.employee_id
            ):
                raise PermissionDeniedError("个人数据权限不允许替其他员工录单")

        if payload.employee_id is not None:
            target_emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == payload.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if target_emp is None:
                raise NotFoundError("目标销售员工不存在")
            if int(target_emp.status or 0) != 1:
                raise BusinessError("目标员工已离职，不能分派订单业绩")

        if (
            ctx is not None
            and not ctx.is_super_admin
            and ctx.data_scope == "SELF"
            and payload.employee_id is None
            and ctx.employee_id is not None
        ):
            employee_id = ctx.employee_id
            attribution_source = "self_scope"
        else:
            employee_id, attribution_source = self._infer_sales_employee(
                shop_id=payload.shop_id,
                explicit_employee_id=payload.employee_id,
                operator_employee_id=operator_employee_id,
            )

        is_brush = payload.order_type == OrderType.BRUSH or payload.is_exclude_stat == 1
        now = _now_naive()

        # 明细必须指向真实存在的启用 SKU（本租户私有或全局共享），否则会产生无法履约的孤儿订单
        requested_sku_ids = {int(item.sku_id) for item in payload.items}
        sku_status_map = {
            int(sid): int(st if st is not None else 1)
            for sid, st in db.session.execute(
                select(ProductSku.id, ProductSku.status).where(
                    ProductSku.id.in_(requested_sku_ids),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        missing = sorted(requested_sku_ids - set(sku_status_map.keys()))
        if missing:
            raise NotFoundError(f"商品 SKU 不存在或已删除: {', '.join(str(s) for s in missing)}")
        disabled_skus = sorted(sid for sid, st in sku_status_map.items() if st != 1)
        if disabled_skus:
            raise BusinessError(f"商品 SKU 已停用，禁止下单: {', '.join(str(s) for s in disabled_skus)}")

        # 解析本单结算方式（现结 / 月结）及应收款到期日
        cust_settlement = customer.settlement_type or SettlementType.PREPAID.value
        if payload.settlement_type is not None:
            resolved_settlement = payload.settlement_type.value
        elif not payload.paid and cust_settlement == SettlementType.MONTHLY.value:
            resolved_settlement = SettlementType.MONTHLY.value
        else:
            resolved_settlement = SettlementType.PREPAID.value

        if resolved_settlement == SettlementType.MONTHLY.value and cust_settlement != SettlementType.MONTHLY.value:
            raise BusinessError("该客户未开通月结结算，请先在客户档案中开启月结并设置结清日")

        if is_after_sale_reissue:
            # 0 元补发单属售后履约，不产生应收：强制现结已付、无到期日，
            # 绝不进入月结账单。
            resolved_settlement = SettlementType.PREPAID.value
            effective_paid = True
            order_due_date = None
        else:
            effective_paid = False if resolved_settlement == SettlementType.MONTHLY.value else bool(payload.paid)
            order_due_date = (
                calc_monthly_due_date(today_cn(), int(customer.monthly_due_day or 15))
                if resolved_settlement == SettlementType.MONTHLY.value
                else None
            )

        try:
            bound_contract = None
            if payload.contract_id is not None:
                from app.services.contract_service import ContractService

                bound_contract = ContractService.bind_sales_order_contract(
                    contract_id=payload.contract_id,
                    customer_id=customer.id,
                    ctx=ctx,
                )

            resolved_order_no = (
                platform_order_no
                if channel == OrderChannel.ONLINE
                else next_doc_no(prefix=DocPrefix.ORDER.value)
            )
            order = OrderInfo(
                shop_id=payload.shop_id,
                order_channel=channel.value,
                platform_order_no=platform_order_no,
                order_no=resolved_order_no,
                order_type=OrderType.BRUSH.value if is_brush else payload.order_type.value,
                customer_id=customer.id,
                employee_id=employee_id,
                consignee=payload.consignee or customer.contact_person,
                consignee_phone=payload.consignee_phone or customer.phone,
                consignee_address=payload.consignee_address,
                order_status=OrderStatus.PAID.value,
                pay_status=OrderPayStatus.PAID.value if effective_paid else OrderPayStatus.UNPAID.value,
                settlement_type=resolved_settlement,
                due_date=order_due_date,
                pay_time=now if effective_paid else None,
                is_exclude_stat=1 if is_brush else 0,
                remark=payload.remark,
                shipping_cost=Decimal("0.00"),
                source_order_id=resolved_source_order_id if is_after_sale_reissue else None,
                source_return_id=payload.source_return_id if is_after_sale_reissue else None,
                contract_id=bound_contract.id if bound_contract is not None else None,
            )
            db.session.add(order)
            try:
                db.session.flush()
            except IntegrityError as exc:
                raise ConflictError(f"订单号「{resolved_order_no}」已存在，请勿重复录单") from exc

            total = Decimal("0.00")
            items: list[OrderItem] = []
            below_cost_items: list[dict[str, Any]] = []
            # 赠品/随单样品/赔偿等 0 元行：本期不设金额阈值、不阻断，全部随单写审计
            free_line_items: list[dict[str, Any]] = []
            # 直接录成交价但系统查不到任何成本的普通行：不阻断开单，统一写审计便于补成本
            missing_cost_items: list[dict[str, Any]] = []
            can_override_pricing = (
                ctx is None
                or ctx.is_super_admin
                or ctx.has_permission("finance:write")
            )
            order_sku_meta = self._load_sku_meta(
                sku_ids={int(it.sku_id) for it in payload.items},
            )
            for item_in in payload.items:
                # Always freeze authoritative live cost snapshot on order creation (never linked dynamically)
                snap = resolve_sku_current_cost(sku_id=item_in.sku_id)
                if snap.cost_source != "NONE":
                    cost_snapshot = snap.cost_price
                    cost_source = snap.cost_source
                elif item_in.manual_cost_price is not None:
                    cost_snapshot = item_in.manual_cost_price.quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    cost_source = "MANUAL"
                else:
                    cost_snapshot = Decimal("0.0000")
                    cost_source = "NONE"

                s_meta = order_sku_meta.get(int(item_in.sku_id), {})
                base_unit = str(s_meta.get("base_unit", "")).strip()
                item_unit = (item_in.unit or "").strip()[:20] or base_unit[:20]
                scaled_cost: Decimal | None = None
                line_type_enum = item_in.line_type
                line_type_value = (
                    line_type_enum.value
                    if isinstance(line_type_enum, OrderItemType)
                    else str(line_type_enum or OrderItemType.NORMAL.value)
                )
                line_reason = getattr(item_in, "line_reason", None) or None
                is_free_line = line_type_value != OrderItemType.NORMAL.value
                sku_label = (
                    s_meta.get("product_name")
                    or s_meta.get("sku_code")
                    or f"SKU#{item_in.sku_id}"
                )

                if is_free_line:
                    # 赠品/随单样品/赔偿：0 元成交、不计应收；仍严格校验单位换算以便正确扣减库存，成本照快照归集
                    unit_scale = sku_unit_scale_factor(
                        item_unit,
                        base_unit,
                        base_unit=base_unit,
                        aux_unit=s_meta.get("aux_unit", ""),
                        unit_conversion=s_meta.get("unit_conversion"),
                        strict=True,
                    )
                    scaled_cost = (cost_snapshot * unit_scale).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    unit_price = Decimal("0.0000")
                elif item_in.unit_price is not None:
                    unit_price = Decimal(item_in.unit_price).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    unit_scale = try_sku_unit_scale_factor(
                        item_unit,
                        base_unit,
                        base_unit=base_unit,
                        aux_unit=s_meta.get("aux_unit", ""),
                        unit_conversion=s_meta.get("unit_conversion"),
                    )
                    if unit_scale is None:
                        sku_label = (
                            s_meta.get("product_name")
                            or s_meta.get("sku_code")
                            or f"SKU#{item_in.sku_id}"
                        )
                        raise BusinessError(
                            f"商品「{sku_label}」的成交单位({item_unit or '未填写'})"
                            f"无法换算为库存基准单位({base_unit or '未配置'})，"
                            "请核对单位或先配置辅助单位换算系数，避免低价校验失效及无法出库"
                        )
                    scaled_cost = (cost_snapshot * unit_scale).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                else:
                    # 成本加成定价必须有可信成本：若批次/报价/历史采购均无成本且未人工兜底，
                    # markup 会加在 0 上得到错误售价并绕过低价风控，直接拦截并提示补成本。
                    if cost_source == "NONE":
                        raise BusinessError(
                            f"商品「{sku_label}」暂无批次库存成本、采购报价或历史采购价，"
                            "无法按“成本+加价金额”自动定价；请直接填写成交单价 unit_price，"
                            "或填写成本兜底单价 manual_cost_price（若成本确为 0 请显式传 0）"
                        )
                    unit_scale = sku_unit_scale_factor(
                        item_unit,
                        base_unit,
                        base_unit=base_unit,
                        aux_unit=s_meta.get("aux_unit", ""),
                        unit_conversion=s_meta.get("unit_conversion"),
                        strict=True,
                    )
                    scaled_cost = (cost_snapshot * unit_scale).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    unit_price = (scaled_cost + (item_in.markup_amount or Decimal("0"))).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    if unit_price < 0:
                        raise BusinessError("加价后的成交单价不能为负数")

                # 直接指定成交价、但无任何成本来源的普通行：不阻断成交，收集后写审计，
                # 避免成本快照长期为 0 导致毛利/赠品成本/低价风控失真而无迹可查。
                if not is_free_line and cost_source == "NONE" and item_in.unit_price is not None:
                    missing_cost_items.append(
                        {
                            "sku_id": item_in.sku_id,
                            "unit": item_unit,
                            "unit_price": str(unit_price),
                            "quantity": str(item_in.quantity),
                        }
                    )

                # 后端权威低价风控：普通业务员禁止低于当前成本底价下单，仅管理员或财务可放行并写入审计日志
                # 赠品/样品/赔偿行本身即 0 元，属于预期让利，不走低价拦截，统一在下方 free_line_items 留痕
                if (
                    not is_brush
                    and not is_free_line
                    and cost_snapshot > Decimal("0.0000")
                    and scaled_cost is not None
                    and unit_price < scaled_cost
                ):
                    sku_label = (
                        s_meta.get("product_name")
                        or s_meta.get("sku_code")
                        or f"SKU#{item_in.sku_id}"
                    )
                    unit_disp = item_unit or base_unit
                    if not can_override_pricing:
                        raise BusinessError(
                            f"商品「{sku_label}」成交单价 ¥{unit_price:.4f}/{unit_disp} "
                            f"低于当前成本底价 ¥{scaled_cost:.4f}/{unit_disp}，"
                            "普通业务员禁止低于成本价下单，请联系管理员或财务放行"
                        )
                    below_cost_items.append(
                        {
                            "sku_id": item_in.sku_id,
                            "unit": unit_disp,
                            "unit_price": str(unit_price),
                            "scaled_cost": str(scaled_cost),
                        }
                    )

                total_price = (item_in.quantity * unit_price).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                total += total_price

                if is_free_line:
                    free_cost_amount = (
                        cost_snapshot * unit_scale * item_in.quantity
                    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    free_line_items.append(
                        {
                            "sku_id": item_in.sku_id,
                            "sku_label": sku_label,
                            "line_type": line_type_value,
                            "reason": line_reason,
                            "quantity": str(item_in.quantity),
                            "unit": item_unit,
                            "unit_price": "0.0000",
                            "cost_snapshot": str(cost_snapshot),
                            "unit_cost": str(scaled_cost) if scaled_cost is not None else None,
                            "cost_amount": str(free_cost_amount),
                            "cost_source": cost_source,
                        }
                    )

                item = OrderItem(
                    order_id=order.id,
                    sku_id=item_in.sku_id,
                    quantity=item_in.quantity,
                    unit=item_unit,
                    unit_price=unit_price,
                    cost_price_snapshot=cost_snapshot,
                    cost_source=cost_source,
                    total_price=total_price,
                    line_type=line_type_value,
                    line_reason=line_reason,
                )
                db.session.add(item)
                items.append(item)

            order.pay_amount = total

            if has_any_comp_line and total == Decimal("0.00") and not is_after_sale_reissue:
                raise BusinessError(
                    "包含赔偿/补发行(COMP)的 0 元订单必须关联原销售单(source_order_id)"
                    "或退货单(source_return_id)，不允许无原单直接创建"
                )

            if total == Decimal("0.00"):
                resolved_settlement = SettlementType.PREPAID.value
                effective_paid = True
                order_due_date = None
                order.settlement_type = resolved_settlement
                order.pay_status = OrderPayStatus.PAID.value
                order.due_date = None
                order.pay_time = now

            # 月结/挂账风控强拦截：先锁定客户行防并发超授信额度；超额或逾期时普通业务员禁止挂账下单（含试图切 PREPAID+paid=False 绕过）
            needs_credit_check = (
                not is_brush
                and not is_after_sale_reissue
                and not effective_paid
                and (
                    resolved_settlement == SettlementType.MONTHLY.value
                    or cust_settlement == SettlementType.MONTHLY.value
                    or Decimal(customer.credit_limit or Decimal("0.00")) > Decimal("0.00")
                )
            )
            if needs_credit_check:
                from app.services.customer_service import CustomerService

                if db.engine.dialect.name != "sqlite":
                    db.session.scalars(
                        select(Customer)
                        .where(
                            Customer.id == customer.id,
                            Customer.deleted_at == DELETED_AT_ZERO,
                        )
                        .with_for_update()
                    ).first()

                credit = CustomerService.compute_credit_summaries(
                    customers=[customer],
                    exclude_order_id=order.id,
                )[customer.id]
                can_override = (
                    ctx is None
                    or ctx.is_super_admin
                    or ctx.has_permission("finance:write")
                )
                if not can_override:
                    if credit["has_overdue"]:
                        raise BusinessError(
                            f"客户「{customer.customer_name}」存在 {credit['overdue_count']} 笔逾期未结款项"
                            f"（共 ¥{credit['overdue_amount']:.2f}），已拦截下单，请联系管理员或财务放行"
                        )
                    limit = Decimal(credit["credit_limit"])
                    projected = Decimal(credit["unpaid_amount"]) + total
                    if limit > Decimal("0.00") and projected > limit:
                        raise BusinessError(
                            f"本次下单后客户累计欠款将达 ¥{projected:.2f}，超出授信额度 ¥{limit:.2f}，"
                            "已拦截下单，请联系管理员或财务放行/调额"
                        )

            # 报单即收款时补一条收款流水（¥0 赠品单不生成 ¥0 流水，避免永久锁死删除）
            if effective_paid and total > Decimal("0.00"):
                db.session.add(
                    OrderPayment(
                        pay_no=next_doc_no(prefix=DocPrefix.PAYMENT.value),
                        order_id=order.id,
                        pay_amount=total,
                        pay_method="order_auto",
                        pay_time=now,
                        status=PaymentRecordStatus.SUCCESS.value,
                        third_party_no="",
                        remark="下单即收款（自动生成）",
                    )
                )

            if customer is not None:
                # 售后补发单不是新的成交下单，不计客户下单次数。
                if not is_brush and not is_after_sale_reissue:
                    customer.order_count = int(customer.order_count or 0) + 1
                existing_rel = db.session.scalars(
                    select(CustomerShopRel).where(
                        CustomerShopRel.customer_id == customer.id,
                        CustomerShopRel.shop_id == payload.shop_id,
                    )
                ).first()
                if existing_rel is None:
                    try:
                        with db.session.begin_nested():
                            db.session.add(
                                CustomerShopRel(
                                    customer_id=customer.id,
                                    shop_id=payload.shop_id,
                                )
                            )
                            db.session.flush()
                    except IntegrityError:
                        pass
                if not is_brush and Decimal(order.pay_amount or Decimal("0.00")) > Decimal("0.00"):
                    from app.services.customer_service import CustomerService

                    CustomerService.advance_follow_stage_on_business_event(
                        customer=customer,
                        target_stage=CustomerFollowStage.WON,
                    )

            order_audit_detail: dict[str, Any] = {
                "order_no": order.order_no,
                "order_channel": order.order_channel,
                "order_type": order.order_type,
                "is_exclude_stat": int(order.is_exclude_stat or 0),
                "shop_id": order.shop_id,
                "customer_id": order.customer_id,
                "pay_amount": str(order.pay_amount),
                "item_count": len(items),
            }
            if below_cost_items:
                order_audit_detail["below_cost_items"] = below_cost_items
            if free_line_items:
                # 本期赠品/样品/赔偿不设金额阈值、不阻断，全部随创建审计留痕，跑一段后再定放行阈值
                order_audit_detail["free_line_items"] = free_line_items
            if missing_cost_items:
                order_audit_detail["missing_cost_items"] = missing_cost_items
            if is_after_sale_reissue:
                order_audit_detail["after_sale_reissue"] = {
                    **reissue_meta,
                    "credit_check_exempt": True,
                }
            if bound_contract is not None:
                order_audit_detail["contract_id"] = bound_contract.id
                order_audit_detail["contract_no"] = bound_contract.contract_no
                AuthService.record_audit(
                    operator_id=operator_employee_id,
                    module="contract",
                    action="link_order",
                    biz_id=bound_contract.id,
                    detail={
                        "contract_no": bound_contract.contract_no,
                        "order_id": order.id,
                        "order_no": order.order_no,
                        "status": bound_contract.status,
                    },
                )
            AuthService.record_audit(
                operator_id=operator_employee_id,
                module="order",
                action="create",
                biz_id=order.id,
                detail=order_audit_detail,
            )
            IdempotencyService.record_key(
                biz_type="sales_order_create",
                effective_key=idem_key,
                biz_id=order.id,
                is_explicit=is_explicit_idem,
                conflict_label="销售下单幂等键",
                request_fingerprint=request_fingerprint,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        data = self._enrich_entity_names(rows=[order.to_dict()])[0]
        data["attribution_source"] = attribution_source
        data["items"] = [i.to_dict() for i in items]
        return data

    def list_orders(
        self,
        *,
        query: OrderQuerySchema,
        ctx: RequestContext,
    ) -> tuple[list[dict[str, Any]], int]:
        self._assert_order_read_perm(ctx)
        stmt = self.order_repo.base_query()
        stmt = AuthService.apply_data_scope_filter(
            stmt,
            ctx=ctx,
            employee_col=OrderInfo.employee_id,
            shop_col=OrderInfo.shop_id,
        )
        if not query.include_brush:
            stmt = stmt.where(OrderInfo.is_exclude_stat == 0)
        if query.shop_id is not None:
            stmt = stmt.where(OrderInfo.shop_id == query.shop_id)
        if query.order_channel is not None:
            stmt = stmt.where(OrderInfo.order_channel == query.order_channel.value)
        if query.entity_id is not None or query.taxpayer_type is not None:
            shop_sq = select(Shop.id).where(
                Shop.deleted_at == DELETED_AT_ZERO,
            )
            if query.entity_id is not None:
                shop_sq = shop_sq.where(Shop.entity_id == query.entity_id)
            if query.taxpayer_type is not None:
                ent_sq = select(LegalEntity.id).where(
                    LegalEntity.taxpayer_type == query.taxpayer_type.value,
                    LegalEntity.deleted_at == DELETED_AT_ZERO,
                )
                shop_sq = shop_sq.where(Shop.entity_id.in_(ent_sq))
            stmt = stmt.where(OrderInfo.shop_id.in_(shop_sq))
        if query.customer_id is not None:
            stmt = stmt.where(OrderInfo.customer_id == query.customer_id)
        if query.employee_id is not None:
            stmt = stmt.where(OrderInfo.employee_id == query.employee_id)
        if query.order_status:
            stmt = stmt.where(OrderInfo.order_status == query.order_status.value)
        if query.keyword:
            like = escape_like(query.keyword)
            cust_sq = select(Customer.id).where(
                Customer.customer_name.ilike(like, escape="\\"),
                Customer.deleted_at == DELETED_AT_ZERO,
            )
            dn_sq = select(DeliveryNote.order_id).where(
                DeliveryNote.tracking_no.ilike(like, escape="\\"),
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
            stmt = stmt.where(
                OrderInfo.order_no.ilike(like, escape="\\")
                | OrderInfo.platform_order_no.ilike(like, escape="\\")
                | OrderInfo.consignee.ilike(like, escape="\\")
                | OrderInfo.customer_id.in_(cust_sq)
                | OrderInfo.id.in_(dn_sq)
            )
        if query.start_date:
            stmt = stmt.where(OrderInfo.created_at >= datetime.combine(query.start_date, time.min))
        if query.end_date:
            stmt = stmt.where(OrderInfo.created_at <= datetime.combine(query.end_date, time.max))
        stmt = stmt.order_by(OrderInfo.id.desc())
        rows, total = self.order_repo.paginate(stmt, page=query.page, page_size=query.page_size)
        enriched = self._enrich_entity_names(rows=[r.to_dict() for r in rows])
        return self._enrich_order_shipping_progress(rows=enriched), total

    def _get_order_checked(
        self,
        *,
        order_id: int,
        ctx: RequestContext | None = None,
        for_update: bool = False,
    ) -> OrderInfo:
        conditions = (
            OrderInfo.id == order_id,
            OrderInfo.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(OrderInfo).where(*conditions)
        if for_update:
            if db.engine.dialect.name == "sqlite":
                # SQLite ignores FOR UPDATE. Take the writer lock before reading totals.
                db.session.execute(
                    update(OrderInfo)
                    .where(*conditions)
                    .values(updated_at=OrderInfo.updated_at)
                    .execution_options(synchronize_session=False)
                )
            else:
                stmt = stmt.with_for_update()
        order = db.session.scalars(stmt).first()
        if order is None:
            raise NotFoundError("销售订单不存在")
        if ctx is not None:
            AuthService.assert_record_in_scope(
                ctx=ctx,
                employee_id=order.employee_id,
                shop_id=order.shop_id,
            )
        return order

    def get_order_detail(
        self,
        *,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        self._assert_order_read_perm(ctx)
        order = self._get_order_checked(order_id=order_id, ctx=ctx)
        items = db.session.scalars(
            select(OrderItem).where(
                OrderItem.order_id == order.id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        item_ids = [i.id for i in items]
        batches = (
            db.session.scalars(
                select(OrderItemBatch).where(
                    OrderItemBatch.order_item_id.in_(item_ids),
                )
            ).all()
            if item_ids
            else []
        )
        deliveries = list(
            db.session.scalars(
                select(DeliveryNote)
                .where(
                    DeliveryNote.order_id == order.id,
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(DeliveryNote.id.asc())
            ).all()
        )
        shipped_by_item: dict[int, Decimal] = (
            {
                int(oi_id): Decimal(qty or Decimal("0"))
                for oi_id, qty in db.session.execute(
                    select(
                        DeliveryItem.order_item_id,
                        func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                    )
                    .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                    .where(
                        DeliveryItem.order_item_id.in_(item_ids),
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .group_by(DeliveryItem.order_item_id)
                ).all()
            }
            if item_ids
            else {}
        )
        refund_only_by_item: dict[int, Decimal] = (
            {
                int(oi_id): Decimal(qty or Decimal("0"))
                for oi_id, qty in db.session.execute(
                    select(
                        SalesReturnItem.order_item_id,
                        func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
                    )
                    .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
                    .where(
                        SalesReturnItem.order_item_id.in_(item_ids),
                        SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                        SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                        SalesReturnNote.status != ReturnStatus.REJECTED.value,
                    )
                    .group_by(SalesReturnItem.order_item_id)
                ).all()
            }
            if item_ids
            else {}
        )
        sku_ids_set = {int(i.sku_id) for i in items}
        sku_meta = self._load_sku_meta(
            sku_ids=sku_ids_set
        )
        ref_today = today_business()
        warehouse_stock_map: dict[str, dict[str, Decimal]] = defaultdict(dict)
        if sku_ids_set:
            stock_rows = db.session.execute(
                select(
                    InventoryBatch.warehouse_id,
                    InventoryBatch.sku_id,
                    func.sum(InventoryBatch.available_qty),
                )
                .where(
                    InventoryBatch.sku_id.in_(sku_ids_set),
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    InventoryBatch.available_qty > 0,
                    (InventoryBatch.expire_date.is_(None))
                    | (InventoryBatch.expire_date >= ref_today),
                )
                .group_by(InventoryBatch.warehouse_id, InventoryBatch.sku_id)
            ).all()
            for wh_id, sid, avail in stock_rows:
                warehouse_stock_map[str(int(wh_id))][str(int(sid))] = Decimal(avail or Decimal("0"))
        payments = db.session.scalars(
            select(OrderPayment).where(
                OrderPayment.order_id == order.id,
            )
        ).all()
        refunds = db.session.scalars(
            select(Refund).where(
                Refund.order_id == order.id,
            )
        ).all()
        brush_cost = db.session.scalars(
            select(BrushOrderCost).where(
                BrushOrderCost.order_id == order.id,
            )
        ).first()

        data = self._enrich_entity_names(rows=[order.to_dict()])[0]
        enriched_items = []
        snapshot_cost_total = Decimal("0.00")
        all_items_shipped = bool(items)
        any_item_shipped = False
        for i in items:
            d = i.to_dict()
            meta = sku_meta.get(int(i.sku_id), {})
            d["sku_code"] = meta.get("sku_code", "")
            d["product_name"] = meta.get("product_name", "")
            d["package_size"] = meta.get("package_size", "")
            d["base_unit"] = meta.get("base_unit", "")
            d["aux_unit"] = meta.get("aux_unit", "")
            d["unit_conversion"] = meta.get("unit_conversion", Decimal("1.0000"))
            shipped_qty = shipped_by_item.get(i.id, Decimal("0.0000"))
            ro_qty = refund_only_by_item.get(i.id, Decimal("0.0000"))
            remaining_qty = max(Decimal(i.quantity) - shipped_qty - ro_qty, Decimal("0.0000"))
            d["shipped_qty"] = shipped_qty
            d["refund_only_qty"] = ro_qty
            d["remaining_qty"] = remaining_qty
            if shipped_qty > 0:
                any_item_shipped = True
            if remaining_qty > 0:
                all_items_shipped = False

            unit_scale = sku_unit_scale_factor(
                i.unit or "",
                meta.get("base_unit", ""),
                base_unit=meta.get("base_unit", ""),
                aux_unit=meta.get("aux_unit", ""),
                unit_conversion=meta.get("unit_conversion"),
            )
            unit_cost_in_order_unit = (Decimal(i.cost_price_snapshot) * unit_scale).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            unit_markup = (Decimal(i.unit_price) - unit_cost_in_order_unit).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            line_cost = (Decimal(i.quantity) * unit_scale * Decimal(i.cost_price_snapshot)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            snapshot_cost_total += line_cost
            d["unit_markup"] = unit_markup
            d["snapshot_line_profit"] = (Decimal(i.total_price) - line_cost).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            enriched_items.append(d)
        data["items"] = enriched_items
        data["snapshot_cost_total"] = snapshot_cost_total
        data["snapshot_profit_est"] = (Decimal(order.pay_amount) - snapshot_cost_total).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        data["batch_allocations"] = [b.to_dict() for b in batches]
        enriched_deliveries = self._enrich_deliveries(deliveries=deliveries, ctx=ctx)
        for idx, dn_dict in enumerate(enriched_deliveries, start=1):
            dn_dict["batch_seq"] = idx
        data["deliveries"] = enriched_deliveries
        data["delivery_count"] = len(enriched_deliveries)
        data["warehouse_stock_map"] = dict(warehouse_stock_map)
        data["warehouse_stock_sku_ids"] = sorted(sku_ids_set)
        if order.order_status in {OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value} or all_items_shipped:
            data["ship_progress"] = "FULL"
        elif any_item_shipped or enriched_deliveries:
            data["ship_progress"] = "PARTIAL"
        else:
            data["ship_progress"] = "UNSHIPPED"
        data["payments"] = [p.to_dict() for p in payments]
        data["refunds"] = [r.to_dict() for r in refunds]
        data["brush_cost"] = brush_cost.to_dict() if brush_cost else None

        # 权威 Decimal 财务台账汇总，避免前端用 JS 浮点重复推算且漏算贷项冲减上限
        cash_paid = sum(
            (Decimal(p.pay_amount or Decimal("0.00")) for p in payments if p.status == PaymentRecordStatus.SUCCESS.value),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cash_refunded = sum(
            (
                Decimal(r.refund_amount or Decimal("0.00"))
                for r in refunds
                if r.status == RefundStatus.SUCCESS.value
                and (r.refund_method or "").strip().lower() != CREDIT_MEMO_METHOD
            ),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        credit_memo_total = sum(
            (
                Decimal(r.refund_amount or Decimal("0.00"))
                for r in refunds
                if r.status == RefundStatus.SUCCESS.value
                and (r.refund_method or "").strip().lower() == CREDIT_MEMO_METHOD
            ),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        order_payable = Decimal(order.pay_amount or Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        receivable_amount = max(
            order_payable - cash_refunded - credit_memo_total, Decimal("0.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        net_paid_amount = max(cash_paid - cash_refunded, Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        unpaid_amount = max(receivable_amount - net_paid_amount, Decimal("0.00")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        cash_refundable_amount = max(
            min(cash_paid - cash_refunded, receivable_amount),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        try:
            risk_mode = str(current_app.config.get("SHIP_PAYMENT_RISK_MODE", "audit") or "audit").lower()
        except RuntimeError:
            risk_mode = "audit"
        data["cash_paid_amount"] = cash_paid
        data["cash_refunded_amount"] = cash_refunded
        data["credit_memo_amount"] = credit_memo_total
        data["receivable_amount"] = receivable_amount
        data["net_paid_amount"] = net_paid_amount
        data["unpaid_amount"] = unpaid_amount
        data["cash_refundable_amount"] = cash_refundable_amount
        data["ship_payment_risk_mode"] = risk_mode
        return data

    @transactional
    def update_order(
        self,
        *,
        order_id: int,
        payload: OrderUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不允许编辑")
        if order.order_status == OrderStatus.FINISHED.value:
            raise BusinessError("已完结的订单不允许编辑")
        if order.order_status in {
            OrderStatus.DELIVERED.value,
            OrderStatus.PARTIAL_DELIVERED.value,
        }:
            protected_fields = ("consignee", "consignee_phone", "consignee_address")
            changed = [
                f
                for f in protected_fields
                if getattr(payload, f, None) is not None
                and getattr(payload, f) != getattr(order, f)
            ]
            if changed:
                raise BusinessError(
                    "订单已发货/部分发货，仅允许修改备注，不能修改收货人、电话或地址"
                )
        if (
            payload.platform_order_no is not None
            and (payload.platform_order_no or "").strip() != (order.platform_order_no or "")
            and order.order_channel == OrderChannel.ONLINE.value
        ):
            raise BusinessError("线上订单号即系统订单号，不允许修改")
        updates = payload.model_dump(exclude_none=True)
        for k, v in updates.items():
            setattr(order, k, v)
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="update",
            biz_id=order.id,
            detail={"order_no": order.order_no, "fields": list(updates.keys())},
        )
        db.session.commit()
        return order.to_dict()

    @transactional
    def assign_sales(
        self,
        *,
        order_id: int,
        employee_id: int,
        reason: str = "",
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能改派销售")
        if order.order_status == OrderStatus.FINISHED.value:
            raise BusinessError("已完结的订单不能改派销售")
        target_emp = db.session.scalars(
            select(Employee).where(
                Employee.id == employee_id,
                Employee.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if target_emp is None:
            raise NotFoundError("目标销售员工不存在")
        if int(target_emp.status or 0) != 1:
            raise BusinessError("目标员工已离职，不能分派订单业绩")
        prev_employee_id = order.employee_id
        order.employee_id = target_emp.id
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="assign_sales",
            biz_id=order.id,
            detail={
                "order_no": order.order_no,
                "from_employee_id": prev_employee_id,
                "to_employee_id": target_emp.id,
                "to_employee_name": target_emp.name,
                "reason": (reason or "").strip(),
            },
        )
        db.session.commit()
        return order.to_dict()

    @transactional
    def finish_order(
        self,
        *,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消订单不能完结")
        if order.order_status == OrderStatus.FINISHED.value:
            return order.to_dict()
        if order.order_status not in {
            OrderStatus.DELIVERED.value,
            OrderStatus.PARTIAL_DELIVERED.value,
        }:
            raise BusinessError("未发货的订单不能直接完结，请先完成发货")
        finish_items = list(
            db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        order.order_status = OrderStatus.FINISHED.value
        order.finish_time = _now_naive()
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="finish",
            biz_id=order.id,
            detail={
                "order_no": order.order_no,
                "items": self._audit_order_items_summary(finish_items),
            },
        )
        db.session.commit()
        return order.to_dict()

    def _guard_statement_before_cancel_or_delete(
        self, *, order: OrderInfo, action_label: str
    ) -> int | None:
        """Prevent breaking confirmed/settled monthly statements; detach from DRAFT statements."""
        if order.statement_id is None:
            return None
        stmt_id = int(order.statement_id)
        st = db.session.scalars(
            select(MonthlyStatement).where(
                MonthlyStatement.id == stmt_id,
                MonthlyStatement.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if st is None:
            order.statement_id = None
            return None
        if st.status in {
            StatementStatus.CONFIRMED.value,
            StatementStatus.PARTIAL.value,
            StatementStatus.SETTLED.value,
        }:
            raise BusinessError(
                f"该订单已纳入已确认或已核销的月结账单({st.statement_no})，禁止直接{action_label}"
            )
        order.statement_id = None
        return stmt_id

    @transactional
    def cancel_order(
        self,
        *,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status in {
            OrderStatus.DELIVERED.value,
            OrderStatus.PARTIAL_DELIVERED.value,
            OrderStatus.FINISHED.value,
        }:
            raise BusinessError("已发货或已完结的订单请走退货退款/完结流程，不能直接取消")
        if order.order_status == OrderStatus.CANCELLED.value:
            return order.to_dict()
        active_reissue_cnt = db.session.scalar(
            select(func.count(OrderInfo.id)).where(
                OrderInfo.source_order_id == order.id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
        )
        if active_reissue_cnt:
            raise BusinessError("该订单存在有效的关联售后补发单，请先取消或删除补发单后再取消原订单")
        existing_delivery = db.session.scalar(
            select(func.count(DeliveryNote.id)).where(
                DeliveryNote.order_id == order.id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        )
        if existing_delivery:
            raise BusinessError("该订单已有部分发货记录，请走退货退款流程，不能直接取消")
        active_return_cnt = db.session.scalar(
            select(func.count(SalesReturnNote.id)).where(
                SalesReturnNote.order_id == order.id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status != ReturnStatus.REJECTED.value,
            )
        )
        if active_return_cnt:
            raise BusinessError("该订单存在未关闭的退货/仅退款单，请先驳回或处理退货单后再取消订单")

        # 已发货拦截之后再卡资金：净收款 > 0 时直接取消会让钱挂在一张已作废订单上，
        # 客户应收/预收与财务流水全部失真；必须先补退款流水（线下退款也需登记）。
        processing_refund_cnt = db.session.scalar(
            select(func.count(Refund.id)).where(
                Refund.order_id == order.id,
                Refund.status.in_(
                    (RefundStatus.PROCESSING.value, RefundStatus.PENDING.value)
                ),
            )
        )
        if processing_refund_cnt:
            raise BusinessError("该订单存在处理中或待审批的退款/调整单，请待审批完成后再取消订单")
        paid_total = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                    OrderPayment.order_id == order.id,
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        refunded_total = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.order_id == order.id,
                    Refund.status == RefundStatus.SUCCESS.value,
                    Refund.refund_method != CREDIT_MEMO_METHOD,
                )
            )
            or Decimal("0.00")
        )
        net_paid = paid_total - refunded_total
        if net_paid > Decimal("0.00"):
            raise BusinessError(
                f"该订单仍有净收款 ¥{net_paid:.2f}（实收 ¥{paid_total:.2f}，"
                f"已退 ¥{refunded_total:.2f}），请先在「财务收退」登记退款后再取消订单；"
                "若已线下退款，请补录退款流水"
            )

        detached_stmt_id = self._guard_statement_before_cancel_or_delete(
            order=order, action_label="取消"
        )
        order.order_status = OrderStatus.CANCELLED.value
        order.cancel_time = _now_naive()
        is_reissue = (
            order.source_order_id is not None or order.source_return_id is not None
        )
        if order.customer_id is not None and order.is_exclude_stat == 0 and not is_reissue:
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == order.customer_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if customer is not None and (customer.order_count or 0) > 0:
                customer.order_count = int(customer.order_count) - 1
        db.session.flush()
        if detached_stmt_id is not None:
            from app.services.finance_service import FinanceService

            FinanceService().recalculate_monthly_statement(
                statement_id=detached_stmt_id
            )
        cancel_items = list(
            db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="cancel",
            biz_id=order.id,
            detail={
                "order_no": order.order_no,
                "items": self._audit_order_items_summary(cancel_items),
            },
        )
        db.session.commit()
        return order.to_dict()

    @transactional
    def delete_order(
        self,
        *,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> None:
        order = self._get_order_checked(
            order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status not in {OrderStatus.PAID.value, OrderStatus.CANCELLED.value}:
            raise BusinessError("仅未发货或已取消订单支持软删除")
        active_reissue_cnt = db.session.scalar(
            select(func.count(OrderInfo.id)).where(
                OrderInfo.source_order_id == order.id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
                OrderInfo.order_status != OrderStatus.CANCELLED.value,
            )
        )
        if active_reissue_cnt:
            raise BusinessError("该订单存在有效的关联售后补发单，请先取消或删除补发单后再删除原订单")
        existing_delivery = db.session.scalar(
            select(func.count(DeliveryNote.id)).where(
                DeliveryNote.order_id == order.id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        )
        if existing_delivery:
            raise BusinessError("该订单已有发货记录，不支持删除")
        existing_return = db.session.scalar(
            select(func.count(SalesReturnNote.id)).where(
                SalesReturnNote.order_id == order.id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            )
        )
        if existing_return:
            raise BusinessError("该订单存在关联退货单，不支持删除")
        # 注意：不能排除 pay_method='order_auto'——下单即收款生成的自动流水同样是
        # 真实资金记录，软删订单后会留下永远无法与订单勾稽的收款，财务对账必然不平。
        payment_count = db.session.scalar(
            select(func.count(OrderPayment.id)).where(
                OrderPayment.order_id == order.id,
                OrderPayment.status.in_(
                    (PaymentRecordStatus.PENDING.value, PaymentRecordStatus.SUCCESS.value)
                ),
            )
        )
        existing_refund = db.session.scalar(
            select(func.count(Refund.id)).where(
                Refund.order_id == order.id,
                Refund.status.in_(
                    (
                        RefundStatus.PENDING.value,
                        RefundStatus.PROCESSING.value,
                        RefundStatus.SUCCESS.value,
                    )
                ),
            )
        )
        if payment_count or existing_refund:
            raise BusinessError(
                "该订单存在财务收款或退款流水（含下单自动收款），禁止删除以保护财务账目完整；"
                "如确需清理，请先完成退款并保留订单作废记录"
            )
        from app.models.order import BrushOrderCost

        brush_cost_cnt = db.session.scalar(
            select(func.count(BrushOrderCost.id)).where(
                BrushOrderCost.order_id == order.id,
            )
        )
        if brush_cost_cnt:
            raise BusinessError("该订单已关联刷单费用记录，禁止直接删除")

        detached_stmt_id = self._guard_statement_before_cancel_or_delete(
            order=order, action_label="删除"
        )
        is_reissue = (
            order.source_order_id is not None or order.source_return_id is not None
        )
        if (
            order.order_status != OrderStatus.CANCELLED.value
            and order.customer_id is not None
            and order.is_exclude_stat == 0
            and not is_reissue
        ):
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == order.customer_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if customer is not None and (customer.order_count or 0) > 0:
                customer.order_count = int(customer.order_count) - 1

        order.soft_delete()
        order_items = db.session.scalars(
            select(OrderItem).where(
                OrderItem.order_id == order.id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        for item in order_items:
            item.soft_delete()
        db.session.flush()
        if detached_stmt_id is not None:
            from app.services.finance_service import FinanceService

            FinanceService().recalculate_monthly_statement(
                statement_id=detached_stmt_id
            )
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="delete",
            biz_id=order.id,
            detail={
                "order_no": order.order_no,
                "items": self._audit_order_items_summary(list(order_items)),
            },
        )
        db.session.commit()

    # --- Deliveries (`delivery_note`, `delivery_item`, `order_item_batch`) ---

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

    @classmethod
    def _try_metric_convert(
        cls, qty: Decimal, from_unit: str | None, to_unit: str | None
    ) -> Decimal | None:
        """Convert between metric weight or volume units; raise on cross-dimension mismatch."""
        f_u = (from_unit or "").strip().lower()
        t_u = (to_unit or "").strip().lower()
        if not f_u or not t_u:
            return None
        if f_u == t_u:
            return qty
        f_in_w, t_in_w = f_u in cls._WEIGHT_TO_G, t_u in cls._WEIGHT_TO_G
        f_in_v, t_in_v = f_u in cls._VOL_TO_ML, t_u in cls._VOL_TO_ML
        if (f_in_w and t_in_v) or (f_in_v and t_in_w):
            raise BusinessError(
                f"重量单位({from_unit})与体积单位({to_unit})跨量纲不兼容，无法自动换算，请核对商品单位"
            )
        if f_in_w and t_in_w:
            raw = qty * cls._WEIGHT_TO_G[f_u] / cls._WEIGHT_TO_G[t_u]
            converted = raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            if qty > 0 and converted <= Decimal("0.0000"):
                raise BusinessError(
                    f"数量 {qty}{from_unit} 换算为 {to_unit} 后低于最小库存精度 0.0001，请调整单位或数量"
                )
            return converted
        if f_in_v and t_in_v:
            raw = qty * cls._VOL_TO_ML[f_u] / cls._VOL_TO_ML[t_u]
            converted = raw.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            if qty > 0 and converted <= Decimal("0.0000"):
                raise BusinessError(
                    f"数量 {qty}{from_unit} 换算为 {to_unit} 后低于最小库存精度 0.0001，请调整单位或数量"
                )
            return converted
        return None

    @classmethod
    def _convert_unit_qty(cls, qty: Decimal, from_unit: str | None, to_unit: str | None) -> Decimal:
        """Convert quantity between standard metric weight/volume units (g/kg/mg/t, ml/L).

        Returns `qty` unchanged if either unit is empty or uses custom packaging units;
        raises BusinessError on weight<->volume dimension conflict or sub-0.0001 underflow.
        """
        converted = cls._try_metric_convert(qty, from_unit, to_unit)
        return converted if converted is not None else qty

    @classmethod
    def _calc_delivery_fulfill_qty(
        cls,
        *,
        req_qty: Decimal,
        req_unit: str,
        effective_sku_id: int,
        o_item: OrderItem,
        explicit_fulfill: Decimal | None,
        remaining: Decimal,
        label_prefix: str = "",
        sku_meta: dict[str, Any] | None = None,
        allow_unconvertible_zero: bool = False,
    ) -> Decimal:
        """Resolve how much of `o_item.quantity` a delivery line fulfills."""
        if remaining <= Decimal("0"):
            raise BusinessError(f"{label_prefix}订单明细 {o_item.id} 已无剩余待发数量，不能继续发货")

        meta = sku_meta or {}
        same_sku = effective_sku_id == int(o_item.sku_id)
        o_unit = (o_item.unit or "").strip().lower()
        if not o_unit and same_sku:
            o_unit = str(meta.get("base_unit", "") or "").strip().lower()
        r_unit = (req_unit or "").strip().lower()

        same_metric = False
        if r_unit and o_unit:
            if r_unit in cls._WEIGHT_TO_G and o_unit in cls._WEIGHT_TO_G:
                same_metric = cls._WEIGHT_TO_G[r_unit] == cls._WEIGHT_TO_G[o_unit]
            elif r_unit in cls._VOL_TO_ML and o_unit in cls._VOL_TO_ML:
                same_metric = cls._VOL_TO_ML[r_unit] == cls._VOL_TO_ML[o_unit]

        same_unit = (not r_unit) or (not o_unit) or (r_unit == o_unit) or same_metric

        if same_sku:
            if same_unit:
                auto_fulfill: Decimal | None = req_qty
            else:
                auto_fulfill = try_sku_unit_convert(
                    req_qty,
                    r_unit,
                    o_unit,
                    base_unit=meta.get("base_unit", ""),
                    aux_unit=meta.get("aux_unit", ""),
                    unit_conversion=meta.get("unit_conversion"),
                )
            if auto_fulfill is not None:
                if explicit_fulfill is not None and (
                    explicit_fulfill.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                    != auto_fulfill.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                ):
                    raise BusinessError(
                        f"{label_prefix}订单明细 {o_item.id} 为同 SKU 且单位可换算，"
                        f"显式折算抵扣量({explicit_fulfill})与实发换算量({auto_fulfill})不一致，禁止手动篡改抵扣量"
                    )
                if auto_fulfill > remaining:
                    raise BusinessError(
                        f"{label_prefix}订单明细 {o_item.id} 发货数量({req_qty}{req_unit}={auto_fulfill}{o_item.unit or o_unit})超过未发数量({remaining})"
                    )
                return auto_fulfill

        if explicit_fulfill is not None:
            if explicit_fulfill > remaining:
                raise BusinessError(f"{label_prefix}订单明细 {o_item.id} 折算抵扣量超过未发数量({remaining})")
            return explicit_fulfill

        converted = try_sku_unit_convert(
            req_qty,
            r_unit,
            o_unit,
            base_unit=meta.get("base_unit", ""),
            aux_unit=meta.get("aux_unit", ""),
            unit_conversion=meta.get("unit_conversion"),
        )
        if converted is not None:
            if converted > remaining:
                raise BusinessError(
                    f"{label_prefix}订单明细 {o_item.id} 发货数量({req_qty}{req_unit}={converted}{o_item.unit or o_unit})超过未发数量({remaining})"
                )
            return converted
        if allow_unconvertible_zero:
            return Decimal("0.0000")
        raise BusinessError(
            f"{label_prefix}订单明细 {o_item.id} 实发单位({req_unit or '未填'})与订单单位({o_item.unit or o_unit or '未填'})无法自动换算，"
            "请显式填写折算抵扣量(order_fulfill_qty)、为SKU配置辅助单位换算系数，或勾选「标记已发齐」"
        )

    @staticmethod
    def _resolve_drop_ship_cost(
        req_cost: Decimal | None,
        o_item: OrderItem,
        is_drop_ship: bool,
    ) -> Decimal:
        """代发单位成本：前端显式传入优先；未传(None)时回退订单行基准单位成本快照。

        不能把“未填写”当成 0，否则部分代发/拆包发货的实际成本静默记 0、毛利虚高。
        非代发(自有库存)不走代发成本，返回 0（实际成本由批次 FEFO 结转）。
        """
        if not is_drop_ship:
            return Decimal("0.0000")
        if req_cost is not None:
            return Decimal(req_cost)
        return Decimal(o_item.cost_price_snapshot or Decimal("0.0000"))

    def _validate_delivery_targets(
        self,
        *,
        warehouse_ids: set[int],
        supplier_ids: set[int],
    ) -> None:
        clean_wh = {int(w) for w in warehouse_ids if w and int(w) > 0}
        if clean_wh:
            found_wh = {
                int(x)
                for x in db.session.scalars(
                    select(Warehouse.id).where(
                        Warehouse.id.in_(clean_wh),
                        Warehouse.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            }
            missing_wh = sorted(clean_wh - found_wh)
            if missing_wh:
                raise NotFoundError(f"出库仓库不存在或已删除: {missing_wh}")

        clean_sup = {int(s) for s in supplier_ids if s and int(s) > 0}
        if clean_sup:
            found_sup = {
                int(x)
                for x in db.session.scalars(
                    select(Supplier.id).where(
                        Supplier.id.in_(clean_sup),
                        Supplier.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            }
            missing_sup = sorted(clean_sup - found_sup)
            if missing_sup:
                raise NotFoundError(f"代发供应商不存在或已删除: {missing_sup}")

    def _validate_delivery_skus(self, *, sku_ids: set[int]) -> None:
        if not sku_ids:
            return
        found = set(
            db.session.scalars(
                select(ProductSku.id).where(
                    ProductSku.id.in_(sku_ids),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        missing = sku_ids - {int(x) for x in found}
        if missing:
            raise NotFoundError(f"实发商品 SKU 不存在: {sorted(missing)}")

    def _assert_stock_execution_perm(
        self, ctx: RequestContext | None, action: str
    ) -> None:
        """实际仓库出入库动作（寄样出库、退货质检回库）仅仓管/管理员可执行。

        销售线可创建寄样/退货申请、填写物流与跟进，但不能直接增减真实库存；
        与订单发货 fulfillment:ship、库存写 inventory:write 口径一致。
        内部任务/脚本调用（ctx=None）不拦截。
        """
        if ctx is None or getattr(ctx, "is_super_admin", False):
            return
        if ctx.has_permission("fulfillment:ship") or ctx.has_permission("inventory:write"):
            return
        raise PermissionDeniedError(
            f"{action}属于仓库执行动作，需要发货/库存权限（仓管或管理员）；"
            "销售可提交申请并跟进物流，实际出库/入库由仓管操作。"
        )

    def _evaluate_ship_payment_risk(
        self, order: OrderInfo, ctx: RequestContext | None
    ) -> dict[str, Any] | None:
        """发货前收款风控（P2-4/L7）。

        - off：不评估返回 None；
        - audit：返回风险 dict（action=warn），不阻断，供审计/响应提示；
        - block：先款后货订单仍有未收余额时，无 finance:write/超管权限直接拦截，
          有权限者放行并标记 action=override。
        月结/已挂账单走授信与账单核销，不在发货环节重复卡；白名单客户直接跳过。
        净未收 = (应付 - 贷项冲减) - (成功收款 - 现金退款)；发货前现金退款会降低
        净已收，因此退现金（含赔偿/退货退款）后仍按实际净收款判断是否满足款到发货。
        """
        mode = str(
            current_app.config.get("SHIP_PAYMENT_CHECK_MODE", "audit") or "audit"
        ).strip().lower()
        if mode == "off":
            return None

        whitelist = current_app.config.get("SHIP_PAYMENT_WHITELIST_CUSTOMER_IDS") or frozenset()
        if order.customer_id and int(order.customer_id) in {int(x) for x in whitelist}:
            return None

        # 以订单自身结算方式为准：月结客户下的现结单(PREPAID)不能借客户月结属性绕过。
        settlement = getattr(order, "settlement_type", None) or SettlementType.PREPAID.value
        if order.statement_id is not None or settlement == SettlementType.MONTHLY.value:
            return None

        payable = Decimal(order.pay_amount or Decimal("0.00"))
        if payable <= Decimal("0.00"):
            return None

        paid_total = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(OrderPayment.pay_amount), Decimal("0.00"))).where(
                    OrderPayment.order_id == order.id,
                    OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
                )
            )
            or Decimal("0.00")
        )
        cash_refund_total = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.order_id == order.id,
                    Refund.status == RefundStatus.SUCCESS.value,
                    func.coalesce(Refund.refund_method, "") != CREDIT_MEMO_METHOD,
                )
            )
            or Decimal("0.00")
        )
        credit_total = Decimal(
            db.session.scalar(
                select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                    Refund.order_id == order.id,
                    Refund.status == RefundStatus.SUCCESS.value,
                    Refund.refund_method == CREDIT_MEMO_METHOD,
                )
            )
            or Decimal("0.00")
        )
        net_cash_paid = max(paid_total - cash_refund_total, Decimal("0.00"))
        receivable = max(payable - credit_total, Decimal("0.00"))
        unpaid = max(receivable - net_cash_paid, Decimal("0.00"))
        if unpaid < Decimal("0.01"):
            return None

        can_override = (
            ctx is None
            or ctx.is_super_admin
            or ctx.has_permission("finance:write")
        )
        risk: dict[str, Any] = {
            "mode": mode,
            "settlement_type": settlement,
            "unpaid_amount": str(unpaid.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "can_override": bool(can_override),
            "action": "warn",
        }
        if mode == "block":
            if not can_override:
                risk["action"] = "blocked"
                raise BusinessError(
                    f"该先款后货订单仍有 ¥{risk['unpaid_amount']} 货款未收，"
                    "按款到发货规则已拦截本次发货；请先登记收款，"
                    "或联系管理员/财务放行后再发货"
                )
            risk["action"] = "override"
        return risk

    @transactional
    def ship_order(
        self,
        *,
        payload: DeliveryCreateSchema,
        operator_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        ship_fingerprint = payload.model_dump(mode="json")
        ship_fingerprint.pop("idempotency_key", None)
        ship_request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="delivery_ship",
            fingerprint_payload=ship_fingerprint,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key, existing_delivery_id, is_explicit_idem = IdempotencyService.check_key(
            biz_type="delivery_ship",
            explicit_key=explicit_idem_key,
            fingerprint_payload=ship_fingerprint,
            conflict_label="订单发货",
        )
        if existing_delivery_id is not None:
            if not IdempotencyService.fingerprint_matches(
                biz_type="delivery_ship",
                effective_key=idem_key,
                expected_fingerprint=ship_request_fingerprint,
            ):
                raise ConflictError(
                    f"订单发货幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                )
            replay_delivery = self.get_delivery_detail(
                delivery_id=int(existing_delivery_id),
                ctx=ctx,
            )
            replay_delivery["idempotent_replay"] = True
            return replay_delivery

        order = self._get_order_checked(
            order_id=payload.order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消订单不能发货")
        if order.order_status == OrderStatus.DELIVERED.value:
            raise BusinessError("已全部发货的订单不能继续发货")
        if order.order_status == OrderStatus.FINISHED.value:
            raise BusinessError("已完结订单不能继续发货")
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))
        if order_payable > Decimal("0.00"):
            total_refunded = Decimal(
                db.session.scalar(
                    select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                        Refund.order_id == order.id,
                        Refund.status == RefundStatus.SUCCESS.value,
                    )
                )
                or Decimal("0.00")
            )
            if total_refunded >= order_payable:
                raise BusinessError("该订单已全额退款，禁止继续发货")
        # 发货收款风控：audit 仅留痕/提示，block 无放行权限时在此抛错（尚未写发货单、未扣库存）
        payment_risk = self._evaluate_ship_payment_risk(order, ctx)
        self._validate_delivery_targets(
            warehouse_ids={payload.warehouse_id} if payload.delivery_type == DeliveryType.SELF else set(),
            supplier_ids={payload.supplier_id} if (payload.delivery_type == DeliveryType.DROP_SHIP and payload.supplier_id) else set(),
        )

        order_items = list(
            db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        if not order_items:
            raise BusinessError("订单无商品明细")
        item_map = {item.id: item for item in order_items}

        shipped_map = {
            row[0]: Decimal(row[1] or Decimal("0"))
            for row in db.session.execute(
                select(
                    DeliveryItem.order_item_id,
                    func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                )
                .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                .where(
                    DeliveryItem.order_item_id.in_(list(item_map.keys())),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryItem.order_item_id)
            ).all()
        }
        # 仅退款(REFUND_ONLY)数量同样扣减可发数量，防止已退货款部分继续发货
        for ro_item_id, ro_qty in db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnItem.order_item_id.in_(list(item_map.keys())),
                SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status != ReturnStatus.REJECTED.value,
            )
            .group_by(SalesReturnItem.order_item_id)
        ).all():
            shipped_map[ro_item_id] = shipped_map.get(ro_item_id, Decimal("0")) + Decimal(ro_qty or Decimal("0"))

        is_drop_ship = payload.delivery_type == DeliveryType.DROP_SHIP

        # (order_item, actual_sku_id, ship_qty, ship_unit, fulfill_qty, drop_cost, remark)
        ship_plan: list[tuple[OrderItem, int, Decimal, str, Decimal, Decimal, str]] = []
        custom_sku_ids: set[int] = set()
        if payload.items:
            plan_sku_ids = {int(o.sku_id) for o in order_items} | {
                int(req_it.sku_id) for req_it in payload.items if req_it.sku_id is not None
            }
            plan_sku_meta = self._load_sku_meta(sku_ids=plan_sku_ids)
            for req_it in payload.items:
                o_item = item_map.get(req_it.order_item_id)
                if o_item is None:
                    raise NotFoundError(f"订单明细 {req_it.order_item_id} 不存在")
                effective_sku_id = int(req_it.sku_id) if req_it.sku_id is not None else int(o_item.sku_id)
                if req_it.sku_id is not None and effective_sku_id != int(o_item.sku_id):
                    custom_sku_ids.add(effective_sku_id)
                shipped_qty = shipped_map.get(o_item.id, Decimal("0"))
                remaining = max(Decimal(o_item.quantity) - shipped_qty, Decimal("0"))
                req_unit = (req_it.unit or "").strip()[:20]
                if not req_unit and effective_sku_id == int(o_item.sku_id):
                    req_unit = (o_item.unit or "").strip()[:20]
                fulfill_qty = self._calc_delivery_fulfill_qty(
                    req_qty=req_it.quantity,
                    req_unit=req_unit,
                    effective_sku_id=effective_sku_id,
                    o_item=o_item,
                    explicit_fulfill=req_it.order_fulfill_qty,
                    remaining=remaining,
                    sku_meta=plan_sku_meta.get(effective_sku_id),
                    allow_unconvertible_zero=bool(payload.mark_completed),
                )
                shipped_map[o_item.id] = shipped_qty + fulfill_qty
                ship_plan.append(
                    (
                        o_item,
                        effective_sku_id,
                        req_it.quantity,
                        req_unit,
                        fulfill_qty,
                        self._resolve_drop_ship_cost(
                            req_it.drop_ship_cost_price, o_item, is_drop_ship
                        ),
                        (req_it.remark or "").strip(),
                    )
                )
            self._validate_delivery_skus(sku_ids=custom_sku_ids)
        else:
            for o_item in order_items:
                remaining = Decimal(o_item.quantity) - shipped_map.get(o_item.id, Decimal("0"))
                if remaining > 0:
                    default_drop_cost = (
                        Decimal(o_item.cost_price_snapshot or Decimal("0.0000"))
                        if is_drop_ship
                        else Decimal("0.0000")
                    )
                    ship_plan.append(
                        (
                            o_item,
                            int(o_item.sku_id),
                            remaining,
                            (o_item.unit or "").strip()[:20],
                            remaining,
                            default_drop_cost,
                            "",
                        )
                    )

        if not ship_plan:
            raise BusinessError("该订单已全部发货，无可发数量")

        now = _now_naive()
        effective_wh_id = 0 if is_drop_ship else payload.warehouse_id

        try:
            delivery = DeliveryNote(
                warehouse_id=effective_wh_id,
                shop_id=order.shop_id,
                delivery_no=next_doc_no(prefix=DocPrefix.DELIVERY.value),
                order_id=order.id,
                logistics_company=payload.logistics_company.value,
                tracking_no=payload.tracking_no,
                shipping_cost=payload.shipping_cost,
                status=DeliveryStatus.SHIPPED.value,
                delivery_type=payload.delivery_type.value,
                supplier_id=payload.supplier_id if is_drop_ship else None,
                remark=payload.remark,
                ship_time=now,
            )
            db.session.add(delivery)
            db.session.flush()

            dn_items: list[DeliveryItem] = []
            batch_allocs: list[OrderItemBatch] = []
            total_cost = Decimal("0.00")
            ship_sku_meta = self._load_sku_meta(
                sku_ids={actual_sku_id for _, actual_sku_id, *_ in ship_plan},
            )
            pending_self_deducts: list[tuple[int, int, OrderItem, DeliveryItem, Decimal]] = []

            for o_item, actual_sku_id, ship_qty, ship_unit, fulfill_qty, drop_cost, item_remark in ship_plan:
                s_meta = ship_sku_meta.get(actual_sku_id, {})
                sku_base_unit = s_meta.get("base_unit", "")
                converted_deduct = try_sku_unit_convert(
                    ship_qty,
                    ship_unit,
                    sku_base_unit,
                    base_unit=sku_base_unit,
                    aux_unit=s_meta.get("aux_unit", ""),
                    unit_conversion=s_meta.get("unit_conversion"),
                )
                if (
                    converted_deduct is None
                    and not is_drop_ship
                    and ship_unit
                    and sku_base_unit
                ):
                    raise BusinessError(
                        f"实发单位({ship_unit})无法换算为库存基准单位({sku_base_unit})，请先为 SKU 配置辅助单位换算系数(aux_unit/unit_conversion)"
                    )
                deduct_qty = converted_deduct if converted_deduct is not None else ship_qty
                dn_item = DeliveryItem(
                    warehouse_id=effective_wh_id,
                    shop_id=order.shop_id,
                    delivery_id=delivery.id,
                    order_item_id=o_item.id,
                    sku_id=actual_sku_id,
                    quantity=ship_qty,
                    unit=ship_unit,
                    order_fulfill_qty=fulfill_qty,
                    remark=item_remark,
                )
                db.session.add(dn_item)
                db.session.flush()
                dn_items.append(dn_item)

                if is_drop_ship:
                    alloc = OrderItemBatch(
                        shop_id=order.shop_id,
                        warehouse_id=0,
                        order_item_id=o_item.id,
                        delivery_item_id=dn_item.id,
                        batch_id=None,
                        quantity=deduct_qty,
                        cost_price=drop_cost,
                    )
                    db.session.add(alloc)
                    batch_allocs.append(alloc)
                    total_cost += (deduct_qty * drop_cost).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                else:
                    pending_self_deducts.append(
                        (effective_wh_id, actual_sku_id, o_item, dn_item, deduct_qty)
                    )

            # 按 (warehouse_id, sku_id) 升序执行 FEFO 扣减，避免多 SKU 并发出库导致 InnoDB 死锁
            for wh_id, actual_sku_id, o_item, dn_item, deduct_qty in sorted(
                pending_self_deducts, key=lambda x: (x[0], x[1], x[3].id)
            ):
                slices = self.inventory_service.deduct_fefo(
                    warehouse_id=wh_id,
                    sku_id=actual_sku_id,
                    qty=deduct_qty,
                    ref_type=InventoryRefType.ORDER.value,
                    ref_id=order.id,
                    operator_id=operator_id,
                    remark=f"发货单 {delivery.delivery_no}",
                    commit=False,
                )
                for sl in slices:
                    alloc = OrderItemBatch(
                        shop_id=order.shop_id,
                        warehouse_id=wh_id,
                        order_item_id=o_item.id,
                        delivery_item_id=dn_item.id,
                        batch_id=sl.batch_id,
                        quantity=sl.qty,
                        cost_price=sl.cost_price,
                    )
                    db.session.add(alloc)
                    batch_allocs.append(alloc)
                    total_cost += (sl.qty * sl.cost_price).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )

            order.shipping_cost = Decimal(order.shipping_cost or Decimal("0.00")) + payload.shipping_cost
            order.delivery_time = now

            # Only transition order_status -> DELIVERED when ALL order items are fully shipped or warehouse marks completed
            new_shipped_map = {
                row[0]: Decimal(row[1] or Decimal("0"))
                for row in db.session.execute(
                    select(
                        DeliveryItem.order_item_id,
                        func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                    )
                    .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                    .where(
                        DeliveryItem.order_item_id.in_(list(item_map.keys())),
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .group_by(DeliveryItem.order_item_id)
                ).all()
            }
            for ro_item_id, ro_qty in db.session.execute(
                select(
                    SalesReturnItem.order_item_id,
                    func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
                )
                .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
                .where(
                    SalesReturnItem.order_item_id.in_(list(item_map.keys())),
                    SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                    SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                    SalesReturnNote.status != ReturnStatus.REJECTED.value,
                )
                .group_by(SalesReturnItem.order_item_id)
            ).all():
                new_shipped_map[ro_item_id] = new_shipped_map.get(ro_item_id, Decimal("0")) + Decimal(
                    ro_qty or Decimal("0")
                )
            all_shipped = bool(payload.mark_completed) or all(
                new_shipped_map.get(o_item.id, Decimal("0")) >= Decimal(o_item.quantity)
                for o_item in order_items
            )
            if all_shipped:
                order.order_status = OrderStatus.DELIVERED.value
            elif order.order_status == OrderStatus.PAID.value:
                # 部分发货单独置状态，避免"既不能完结也不能取消"的死锁
                order.order_status = OrderStatus.PARTIAL_DELIVERED.value
            AuthService.record_audit(
                operator_id=operator_id if operator_id is not None else (ctx.employee_id if ctx else None),
                module="fulfillment",
                action="ship",
                biz_id=delivery.id,
                detail={
                    "delivery_no": delivery.delivery_no,
                    "order_id": order.id,
                    "order_no": order.order_no,
                    "delivery_type": delivery.delivery_type,
                    "all_shipped": all_shipped,
                    "items": [
                        {
                            "order_item_id": int(o_item.id),
                            "sku_id": int(actual_sku_id),
                            "line_type": str(o_item.line_type or OrderItemType.NORMAL.value),
                            "quantity": str(ship_qty),
                            "unit": str(ship_unit or ""),
                        }
                        for o_item, actual_sku_id, ship_qty, ship_unit, *_ in ship_plan
                    ],
                    **({"payment_risk": payment_risk} if payment_risk is not None else {}),
                },
            )
            IdempotencyService.record_key(
                biz_type="delivery_ship",
                effective_key=idem_key,
                biz_id=delivery.id,
                is_explicit=is_explicit_idem,
                conflict_label="发货幂等键",
                request_fingerprint=ship_request_fingerprint,
            )
            delivery_id = int(delivery.id)
            delivery_company = str(delivery.logistics_company or "")
            delivery_tracking = str(delivery.tracking_no or "").strip()
            consignee_phone = order.consignee_phone
            order_status_val = order.order_status
            batch_alloc_dicts = [a.to_dict() for a in batch_allocs]
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        if delivery_tracking:
            try:
                from app.services.logistics_service import LogisticsService

                LogisticsService().register_tracking(
                    logistics_company=delivery_company,
                    tracking_no=delivery_tracking,
                    phone=consignee_phone,
                )
            except Exception:
                logger.warning(
                    "Best-effort logistics registration failed for delivery %s",
                    delivery_id,
                    exc_info=True,
                )

        dn_fresh = db.session.get(DeliveryNote, delivery_id) or delivery
        data = self._enrich_deliveries(deliveries=[dn_fresh], ctx=ctx)[0]
        data["batch_allocations"] = batch_alloc_dicts
        data["shipment_cost_amount"] = total_cost
        data["order_status"] = order_status_val
        data["all_shipped"] = all_shipped
        data["ship_progress"] = "FULL" if all_shipped else "PARTIAL"
        if payment_risk is not None:
            data["payment_warning"] = payment_risk
        return data

    @transactional
    def ship_order_batch(
        self,
        *,
        payload: DeliveryBatchCreateSchema,
        operator_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        """Atomically create multiple deliveries for one order (e.g., item A from warehouse + item B drop-ship)."""
        batch_fingerprint = payload.model_dump(mode="json")
        batch_fingerprint.pop("idempotency_key", None)
        batch_request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="delivery_ship_batch",
            fingerprint_payload=batch_fingerprint,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key, existing_batch_ref, is_explicit_idem = IdempotencyService.check_key(
            biz_type="delivery_ship_batch",
            explicit_key=explicit_idem_key,
            fingerprint_payload=batch_fingerprint,
            conflict_label="批量发货",
        )
        if existing_batch_ref is not None:
            # 重放前先做权限/数据范围校验：缓存响应包含完整发货明细，
            # 不能因为拿着旧幂等键就绕过仓管权限或跨店铺可见性。
            self._assert_stock_execution_perm(ctx, "批量发货")
            self._get_order_checked(
                order_id=payload.order_id, ctx=ctx, for_update=False
            )
            if not IdempotencyService.fingerprint_matches(
                biz_type="delivery_ship_batch",
                effective_key=idem_key,
                expected_fingerprint=batch_request_fingerprint,
            ):
                raise ConflictError(
                    f"批量发货幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                )
            replay_batch = IdempotencyService.replay_response(
                biz_type="delivery_ship_batch",
                effective_key=idem_key,
                expected_fingerprint=batch_request_fingerprint,
            )
            if replay_batch is None:
                raise ConflictError(
                    f"批量发货幂等键「{idem_key}」已处理，已拦截重复提交"
                )
            replay_batch["idempotent_replay"] = True
            return replay_batch

        order = self._get_order_checked(
            order_id=payload.order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消订单不能发货")
        if order.order_status == OrderStatus.DELIVERED.value:
            raise BusinessError("已全部发货的订单不能继续发货")
        if order.order_status == OrderStatus.FINISHED.value:
            raise BusinessError("已完结订单不能继续发货")
        order_payable = Decimal(order.pay_amount or Decimal("0.00"))
        if order_payable > Decimal("0.00"):
            total_refunded = Decimal(
                db.session.scalar(
                    select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                        Refund.order_id == order.id,
                        Refund.status == RefundStatus.SUCCESS.value,
                    )
                )
                or Decimal("0.00")
            )
            if total_refunded >= order_payable:
                raise BusinessError("该订单已全额退款，禁止继续发货")
        # 批量发货同样执行收款风控：block 无权限即整单回滚；audit/override 结果
        # 保留到 ship_batch 审计与接口返回，避免批量拆包绕过留痕。
        payment_risk = self._evaluate_ship_payment_risk(order, ctx)
        self._validate_delivery_targets(
            warehouse_ids={pkg.warehouse_id for pkg in payload.packages if pkg.delivery_type == DeliveryType.SELF},
            supplier_ids={pkg.supplier_id for pkg in payload.packages if pkg.delivery_type == DeliveryType.DROP_SHIP and pkg.supplier_id},
        )

        order_items = list(
            db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        if not order_items:
            raise BusinessError("订单无商品明细")
        item_map = {item.id: item for item in order_items}

        shipped_map = {
            row[0]: Decimal(row[1] or Decimal("0"))
            for row in db.session.execute(
                select(
                    DeliveryItem.order_item_id,
                    func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                )
                .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                .where(
                    DeliveryItem.order_item_id.in_(list(item_map.keys())),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryItem.order_item_id)
            ).all()
        }
        # 仅退款(REFUND_ONLY)数量同样扣减可发数量，防止已退货款部分继续发货
        for ro_item_id, ro_qty in db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnItem.order_item_id.in_(list(item_map.keys())),
                SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                SalesReturnNote.status != ReturnStatus.REJECTED.value,
            )
            .group_by(SalesReturnItem.order_item_id)
        ).all():
            shipped_map[ro_item_id] = shipped_map.get(ro_item_id, Decimal("0")) + Decimal(ro_qty or Decimal("0"))

        # Pre-validate cumulative quantities across all packages in this batch
        package_plans: list[
            tuple[Any, list[tuple[OrderItem, int, Decimal, str, Decimal, Decimal, str]]]
        ] = []
        custom_sku_ids: set[int] = set()
        batch_plan_sku_ids = {int(o.sku_id) for o in order_items} | {
            int(req_it.sku_id)
            for pkg in payload.packages
            for req_it in pkg.items
            if req_it.sku_id is not None
        }
        batch_plan_sku_meta = self._load_sku_meta(sku_ids=batch_plan_sku_ids)
        for pkg_idx, pkg in enumerate(payload.packages, start=1):
            pkg_items: list[tuple[OrderItem, int, Decimal, str, Decimal, Decimal, str]] = []
            for req_it in pkg.items:
                o_item = item_map.get(req_it.order_item_id)
                if o_item is None:
                    raise NotFoundError(f"包裹 {pkg_idx} 中的订单明细 {req_it.order_item_id} 不存在")
                effective_sku_id = int(req_it.sku_id) if req_it.sku_id is not None else int(o_item.sku_id)
                if req_it.sku_id is not None and effective_sku_id != int(o_item.sku_id):
                    custom_sku_ids.add(effective_sku_id)
                shipped_qty = shipped_map.get(o_item.id, Decimal("0"))
                remaining = max(Decimal(o_item.quantity) - shipped_qty, Decimal("0"))
                req_unit = (req_it.unit or "").strip()[:20]
                if not req_unit and effective_sku_id == int(o_item.sku_id):
                    req_unit = (o_item.unit or "").strip()[:20]
                fulfill_qty = self._calc_delivery_fulfill_qty(
                    req_qty=req_it.quantity,
                    req_unit=req_unit,
                    effective_sku_id=effective_sku_id,
                    o_item=o_item,
                    explicit_fulfill=req_it.order_fulfill_qty,
                    remaining=remaining,
                    label_prefix=f"包裹 {pkg_idx} ",
                    sku_meta=batch_plan_sku_meta.get(effective_sku_id),
                    allow_unconvertible_zero=bool(payload.mark_completed),
                )
                shipped_map[o_item.id] = shipped_qty + fulfill_qty
                pkg_items.append(
                    (
                        o_item,
                        effective_sku_id,
                        req_it.quantity,
                        req_unit,
                        fulfill_qty,
                        self._resolve_drop_ship_cost(
                            req_it.drop_ship_cost_price,
                            o_item,
                            pkg.delivery_type == DeliveryType.DROP_SHIP,
                        ),
                        (req_it.remark or "").strip(),
                    )
                )
            package_plans.append((pkg, pkg_items))
        self._validate_delivery_skus(sku_ids=custom_sku_ids)

        now = _now_naive()
        created_deliveries: list[DeliveryNote] = []

        try:
            total_shipping_cost = Decimal("0.00")
            batch_sku_meta = self._load_sku_meta(
                sku_ids={
                    actual_sku_id
                    for _, pkg_items in package_plans
                    for _, actual_sku_id, *_ in pkg_items
                },
            )
            pending_batch_deducts: list[tuple[int, int, OrderItem, DeliveryItem, Decimal, str]] = []
            for pkg, pkg_items in package_plans:
                is_drop_ship = pkg.delivery_type == DeliveryType.DROP_SHIP
                effective_wh_id = 0 if is_drop_ship else pkg.warehouse_id

                delivery = DeliveryNote(
                    warehouse_id=effective_wh_id,
                    shop_id=order.shop_id,
                    delivery_no=next_doc_no(prefix=DocPrefix.DELIVERY.value),
                    order_id=order.id,
                    logistics_company=pkg.logistics_company.value,
                    tracking_no=(pkg.tracking_no or "").strip(),
                    shipping_cost=pkg.shipping_cost,
                    status=DeliveryStatus.SHIPPED.value,
                    delivery_type=pkg.delivery_type.value,
                    supplier_id=pkg.supplier_id if is_drop_ship else None,
                    remark=(pkg.remark or "").strip(),
                    ship_time=now,
                )
                db.session.add(delivery)
                db.session.flush()
                created_deliveries.append(delivery)
                total_shipping_cost += Decimal(pkg.shipping_cost)

                for o_item, actual_sku_id, ship_qty, ship_unit, fulfill_qty, drop_cost, item_remark in pkg_items:
                    s_meta = batch_sku_meta.get(actual_sku_id, {})
                    sku_base_unit = s_meta.get("base_unit", "")
                    converted_deduct = try_sku_unit_convert(
                        ship_qty,
                        ship_unit,
                        sku_base_unit,
                        base_unit=sku_base_unit,
                        aux_unit=s_meta.get("aux_unit", ""),
                        unit_conversion=s_meta.get("unit_conversion"),
                    )
                    if (
                        converted_deduct is None
                        and not is_drop_ship
                        and ship_unit
                        and sku_base_unit
                        and not (payload.mark_completed and actual_sku_id != int(o_item.sku_id))
                    ):
                        raise BusinessError(
                            f"实发单位({ship_unit})无法换算为库存基准单位({sku_base_unit})，请先为 SKU 配置辅助单位换算系数(aux_unit/unit_conversion)"
                        )
                    deduct_qty = converted_deduct if converted_deduct is not None else ship_qty
                    dn_item = DeliveryItem(
                        warehouse_id=effective_wh_id,
                        shop_id=order.shop_id,
                        delivery_id=delivery.id,
                        order_item_id=o_item.id,
                        sku_id=actual_sku_id,
                        quantity=ship_qty,
                        unit=ship_unit,
                        order_fulfill_qty=fulfill_qty,
                        remark=item_remark,
                    )
                    db.session.add(dn_item)
                    db.session.flush()

                    if is_drop_ship:
                        db.session.add(
                            OrderItemBatch(
                                shop_id=order.shop_id,
                                warehouse_id=0,
                                order_item_id=o_item.id,
                                delivery_item_id=dn_item.id,
                                batch_id=None,
                                quantity=deduct_qty,
                                cost_price=drop_cost,
                            )
                        )
                    else:
                        pending_batch_deducts.append(
                            (
                                effective_wh_id,
                                actual_sku_id,
                                o_item,
                                dn_item,
                                deduct_qty,
                                delivery.delivery_no,
                            )
                        )

            for wh_id, actual_sku_id, o_item, dn_item, deduct_qty, d_no in sorted(
                pending_batch_deducts, key=lambda x: (x[0], x[1], x[3].id)
            ):
                slices = self.inventory_service.deduct_fefo(
                    warehouse_id=wh_id,
                    sku_id=actual_sku_id,
                    qty=deduct_qty,
                    ref_type=InventoryRefType.ORDER.value,
                    ref_id=order.id,
                    operator_id=operator_id,
                    remark=f"发货单 {d_no}",
                    commit=False,
                )
                for sl in slices:
                    db.session.add(
                        OrderItemBatch(
                            shop_id=order.shop_id,
                            warehouse_id=wh_id,
                            order_item_id=o_item.id,
                            delivery_item_id=dn_item.id,
                            batch_id=sl.batch_id,
                            quantity=sl.qty,
                            cost_price=sl.cost_price,
                        )
                    )

            order.shipping_cost = Decimal(order.shipping_cost or Decimal("0.00")) + total_shipping_cost
            order.delivery_time = now

            new_shipped_map = {
                row[0]: Decimal(row[1] or Decimal("0"))
                for row in db.session.execute(
                    select(
                        DeliveryItem.order_item_id,
                        func.sum(func.coalesce(DeliveryItem.order_fulfill_qty, DeliveryItem.quantity)),
                    )
                    .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                    .where(
                        DeliveryItem.order_item_id.in_(list(item_map.keys())),
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .group_by(DeliveryItem.order_item_id)
                ).all()
            }
            for ro_item_id, ro_qty in db.session.execute(
                select(
                    SalesReturnItem.order_item_id,
                    func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
                )
                .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
                .where(
                    SalesReturnItem.order_item_id.in_(list(item_map.keys())),
                    SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                    SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                    SalesReturnNote.status != ReturnStatus.REJECTED.value,
                )
                .group_by(SalesReturnItem.order_item_id)
            ).all():
                new_shipped_map[ro_item_id] = new_shipped_map.get(ro_item_id, Decimal("0")) + Decimal(
                    ro_qty or Decimal("0")
                )
            all_shipped = bool(payload.mark_completed) or all(
                new_shipped_map.get(o_item.id, Decimal("0")) >= Decimal(o_item.quantity)
                for o_item in order_items
            )
            if all_shipped:
                order.order_status = OrderStatus.DELIVERED.value
            elif order.order_status == OrderStatus.PAID.value:
                # 部分发货单独置状态，避免"既不能完结也不能取消"的死锁
                order.order_status = OrderStatus.PARTIAL_DELIVERED.value
            AuthService.record_audit(
                operator_id=operator_id if operator_id is not None else (ctx.employee_id if ctx else None),
                module="fulfillment",
                action="ship_batch",
                biz_id=order.id,
                detail={
                    "order_no": order.order_no,
                    "delivery_nos": [d.delivery_no for d in created_deliveries],
                    "delivery_count": len(created_deliveries),
                    "all_shipped": all_shipped,
                    "items": [
                        {
                            "order_item_id": int(o_item.id),
                            "sku_id": int(actual_sku_id),
                            "line_type": str(o_item.line_type or OrderItemType.NORMAL.value),
                            "quantity": str(ship_qty),
                            "unit": str(ship_unit or ""),
                        }
                        for _, pkg_items in package_plans
                        for o_item, actual_sku_id, ship_qty, ship_unit, *_ in pkg_items
                    ],
                    **(
                        {"payment_risk": payment_risk}
                        if payment_risk is not None
                        else {}
                    ),
                },
            )
            enriched = self._enrich_deliveries(deliveries=created_deliveries, ctx=ctx)
            result = {
                "order_id": order.id,
                "order_no": order.order_no,
                "order_status": order.order_status,
                "all_shipped": all_shipped,
                "ship_progress": "FULL" if all_shipped else "PARTIAL",
                "delivery_count": len(enriched),
                "deliveries": enriched,
                **(
                    {"payment_warning": payment_risk}
                    if payment_risk is not None
                    else {}
                ),
            }
            IdempotencyService.record_key(
                biz_type="delivery_ship_batch",
                effective_key=idem_key,
                biz_id=order.id,
                is_explicit=is_explicit_idem,
                conflict_label="批量发货幂等键",
                response_data=result,
                request_fingerprint=batch_request_fingerprint,
            )
            to_register = [
                (str(d.logistics_company or ""), str(d.tracking_no or "").strip())
                for d in created_deliveries
                if str(d.tracking_no or "").strip()
            ]
            created_delivery_ids = [int(d.id) for d in created_deliveries]
            consignee_phone = order.consignee_phone
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        if to_register:
            try:
                from app.services.logistics_service import LogisticsService

                logistics_svc = LogisticsService()
                for company, tracking_no in to_register:
                    logistics_svc.register_tracking(
                        logistics_company=company,
                        tracking_no=tracking_no,
                        phone=consignee_phone,
                    )
                fresh_deliveries = list(
                    db.session.scalars(
                        select(DeliveryNote)
                        .where(DeliveryNote.id.in_(created_delivery_ids))
                        .order_by(DeliveryNote.id.asc())
                    ).all()
                )
                if fresh_deliveries:
                    result["deliveries"] = self._enrich_deliveries(
                        deliveries=fresh_deliveries, ctx=ctx
                    )
            except Exception:
                logger.warning(
                    "Best-effort logistics registration failed on ship_order_batch order %s",
                    result["order_id"],
                    exc_info=True,
                )

        return result

    def list_deliveries(
        self,
        *,
        query: DeliveryQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(DeliveryNote).where(
            DeliveryNote.deleted_at == DELETED_AT_ZERO,
        )
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope != "COMPANY":
            if ctx.data_scope == "SHOP":
                stmt = stmt.where(
                    DeliveryNote.shop_id.in_(ctx.shop_ids)
                    if ctx.shop_ids
                    else DeliveryNote.id == -1
                )
            elif ctx.data_scope == "SELF":
                if ctx.employee_id is None:
                    stmt = stmt.where(DeliveryNote.id == -1)
                else:
                    own_orders = select(OrderInfo.id).where(
                        OrderInfo.employee_id == ctx.employee_id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                    )
                    stmt = stmt.where(DeliveryNote.order_id.in_(own_orders))
        if query.order_id is not None:
            stmt = stmt.where(DeliveryNote.order_id == query.order_id)
        if query.shop_id is not None:
            stmt = stmt.where(DeliveryNote.shop_id == query.shop_id)
        if query.warehouse_id is not None:
            stmt = stmt.where(DeliveryNote.warehouse_id == query.warehouse_id)
        if query.delivery_type:
            stmt = stmt.where(DeliveryNote.delivery_type == query.delivery_type)
        if query.status:
            stmt = stmt.where(DeliveryNote.status == query.status)
        if query.keyword:
            like = escape_like(query.keyword)
            stmt = stmt.where(
                DeliveryNote.delivery_no.ilike(like, escape="\\") | DeliveryNote.tracking_no.ilike(like, escape="\\")
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(DeliveryNote.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_deliveries(deliveries=rows, ctx=ctx), total

    def _assert_order_linked_scope(
        self,
        *,
        order_id: int,
        shop_id: int | None,
        ctx: RequestContext | None,
    ) -> None:
        if ctx is None:
            return
        order_emp_id = db.session.scalar(
            select(OrderInfo.employee_id).where(
                OrderInfo.id == order_id,
                OrderInfo.deleted_at == DELETED_AT_ZERO,
            )
        )
        AuthService.assert_record_in_scope(
            ctx=ctx,
            employee_id=int(order_emp_id) if order_emp_id is not None else None,
            shop_id=shop_id,
        )

    def get_delivery_detail(
        self,
        *,
        delivery_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        dn = db.session.scalars(
            select(DeliveryNote).where(
                DeliveryNote.id == delivery_id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dn is None:
            raise NotFoundError("发货单不存在")
        self._assert_order_linked_scope(
            order_id=dn.order_id,
            shop_id=dn.shop_id,
            ctx=ctx,
        )
        data = self._enrich_deliveries(deliveries=[dn], ctx=ctx)[0]
        item_ids = [it["id"] for it in data["items"]]
        allocs = (
            db.session.scalars(
                select(OrderItemBatch).where(
                    OrderItemBatch.delivery_item_id.in_(item_ids),
                )
            ).all()
            if item_ids
            else []
        )
        data["batch_allocations"] = [a.to_dict() for a in allocs]
        return data

    @transactional
    def sign_delivery(
        self,
        *,
        delivery_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        dn_conds = (
            DeliveryNote.id == delivery_id,
            DeliveryNote.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(DeliveryNote).where(*dn_conds)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(DeliveryNote)
                .where(*dn_conds)
                .values(updated_at=DeliveryNote.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        dn = db.session.scalars(stmt).first()
        if dn is None:
            raise NotFoundError("发货单不存在")
        self._assert_order_linked_scope(
            order_id=dn.order_id,
            shop_id=dn.shop_id,
            ctx=ctx,
        )
        if dn.status == DeliveryStatus.SIGNED.value:
            return dn.to_dict()
        if dn.status != DeliveryStatus.SHIPPED.value:
            raise BusinessError(f"发货单当前状态({dn.status})不允许直接确认签收")
        dn.status = DeliveryStatus.SIGNED.value
        dn.sign_time = _now_naive()
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="fulfillment",
            action="sign_delivery",
            biz_id=dn.id,
            detail={"delivery_no": dn.delivery_no, "order_id": dn.order_id},
        )
        db.session.commit()
        return dn.to_dict()

    def update_delivery_tracking(
        self,
        *,
        delivery_id: int,
        payload: DeliveryTrackingUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        """Upload or correct carrier & tracking_no on an existing delivery, then best-effort sync trace."""
        if (
            ctx is not None
            and not ctx.is_super_admin
            and not ctx.has_permission("fulfillment:ship")
        ):
            raise PermissionDeniedError("缺少操作权限: fulfillment:ship")

        try:
            dn_conds = (
                DeliveryNote.id == delivery_id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
            stmt = select(DeliveryNote).where(*dn_conds)
            if db.engine.dialect.name == "sqlite":
                db.session.execute(
                    update(DeliveryNote)
                    .where(*dn_conds)
                    .values(updated_at=DeliveryNote.updated_at)
                    .execution_options(synchronize_session=False)
                )
            else:
                stmt = stmt.with_for_update()
            dn = db.session.scalars(stmt).first()
            if dn is None:
                raise NotFoundError("发货单不存在")

            order = db.session.scalars(
                select(OrderInfo).where(
                    OrderInfo.id == dn.order_id,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if order is None:
                raise NotFoundError("关联销售订单不存在")
            if ctx is not None:
                AuthService.assert_record_in_scope(
                    ctx=ctx,
                    employee_id=order.employee_id,
                    shop_id=order.shop_id,
                )
            if order.order_status == OrderStatus.CANCELLED.value:
                raise BusinessError("已取消订单的发货单不允许修改物流单号")

            old_company = str(dn.logistics_company or "")
            old_tracking = str(dn.tracking_no or "")
            new_company = payload.logistics_company.value
            new_tracking = payload.tracking_no.strip()

            dn.logistics_company = new_company
            dn.tracking_no = new_tracking
            AuthService.record_audit(
                operator_id=ctx.employee_id if ctx else None,
                module="fulfillment",
                action="update_delivery_tracking",
                biz_id=dn.id,
                detail={
                    "delivery_no": dn.delivery_no,
                    "order_id": order.id,
                    "order_no": order.order_no,
                    "old_logistics_company": old_company,
                    "new_logistics_company": new_company,
                    "old_tracking_no": old_tracking,
                    "new_tracking_no": new_tracking,
                },
            )
            dn_id = int(dn.id)
            consignee_phone = order.consignee_phone
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        try:
            from app.services.logistics_service import LogisticsService

            LogisticsService().register_tracking(
                logistics_company=new_company,
                tracking_no=new_tracking,
                phone=consignee_phone,
            )
        except Exception:
            logger.warning(
                "Best-effort logistics registration failed after tracking update for delivery %s",
                dn_id,
                exc_info=True,
            )

        return self.get_delivery_detail(delivery_id=dn_id, ctx=ctx)

    # --- Sales Returns (`sales_return_note`, `sales_return_item`) ---

    def _load_return_balances(
        self, *, order_id: int, order_items: dict[int, OrderItem]
    ) -> tuple[dict[int, Decimal], dict[int, dict[int | None, ReturnBatchBalance]]]:
        """Subtract recorded returns from original shipment quantities (normalized to order_item unit)."""
        balances: dict[int, dict[int | None, ReturnBatchBalance]] = defaultdict(dict)
        allocation_rows = db.session.execute(
            select(
                OrderItemBatch.order_item_id,
                OrderItemBatch.batch_id,
                OrderItemBatch.quantity,
                OrderItemBatch.warehouse_id.label("shipped_warehouse_id"),
                InventoryBatch.warehouse_id,
                InventoryBatch.sku_id,
                ProductSku.base_unit.label("batch_base_unit"),
                ProductSku.aux_unit.label("batch_aux_unit"),
                ProductSku.unit_conversion.label("batch_unit_conversion"),
                DeliveryItem.sku_id.label("delivery_sku_id"),
                DeliveryItem.quantity.label("delivery_qty"),
                DeliveryItem.unit.label("delivery_unit"),
                DeliveryItem.order_fulfill_qty.label("delivery_fulfill_qty"),
            )
            .outerjoin(
                InventoryBatch,
                (InventoryBatch.id == OrderItemBatch.batch_id)
                & (InventoryBatch.deleted_at == DELETED_AT_ZERO),
            )
            .outerjoin(ProductSku, ProductSku.id == InventoryBatch.sku_id)
            .outerjoin(
                DeliveryItem,
                (DeliveryItem.id == OrderItemBatch.delivery_item_id)
            )
            .outerjoin(
                DeliveryNote,
                (DeliveryNote.id == DeliveryItem.delivery_id)
            )
            .where(
                OrderItemBatch.order_item_id.in_(order_items),
                DeliveryItem.id.is_(None) | (DeliveryNote.deleted_at == DELETED_AT_ZERO),
            )
            .order_by(OrderItemBatch.id)
        ).all()

        # Precompute total physical batch qty per delivery_item_id for proportional custom-spec mapping
        for row in allocation_rows:
            (
                item_id,
                batch_id,
                raw_batch_qty,
                shipped_warehouse_id,
                warehouse_id,
                _batch_sku_id,
                batch_base_unit,
                batch_aux_unit,
                batch_unit_conversion,
                _dn_sku_id,
                dn_qty,
                dn_unit,
                dn_fulfill_qty,
            ) = row
            batch_qty = Decimal(raw_batch_qty or Decimal("0"))
            if batch_qty <= Decimal("0"):
                continue
            if batch_id is None and shipped_warehouse_id == 0:
                warehouse_id = 0  # Supplier-fulfilled units have no local stock to restore.
            elif warehouse_id is None or shipped_warehouse_id not in (0, warehouse_id):
                continue

            o_item = order_items[item_id]
            o_unit = (o_item.unit or "").strip()
            source_unit = (batch_base_unit or dn_unit or "").strip()

            is_substituted_sku = (
                _batch_sku_id is not None
                and int(_batch_sku_id) != int(o_item.sku_id)
            )
            converted_to_order: Decimal | None = None
            if not (
                is_substituted_sku
                and dn_fulfill_qty is not None
                and Decimal(dn_fulfill_qty) > Decimal("0")
            ):
                try:
                    converted_to_order = try_sku_unit_convert(
                        batch_qty,
                        source_unit,
                        o_unit,
                        base_unit=batch_base_unit,
                        aux_unit=batch_aux_unit,
                        unit_conversion=batch_unit_conversion,
                    )
                except BusinessError:
                    converted_to_order = None

            if converted_to_order is not None and converted_to_order > Decimal("0"):
                order_equiv_qty = converted_to_order
            elif (
                dn_fulfill_qty is not None
                and Decimal(dn_fulfill_qty) > Decimal("0")
                and dn_qty is not None
                and Decimal(dn_qty) > Decimal("0")
            ):
                # Custom packaging/substitute ratio: e.g. 2 bags shipped fulfilling 1 order unit
                dn_stock_qty = batch_qty
                try:
                    dn_conv = try_sku_unit_convert(
                        Decimal(dn_qty),
                        dn_unit,
                        batch_base_unit,
                        base_unit=batch_base_unit,
                        aux_unit=batch_aux_unit,
                        unit_conversion=batch_unit_conversion,
                    )
                except BusinessError:
                    dn_conv = None
                dn_total_in_base = dn_conv if (dn_conv is not None and dn_conv > Decimal("0")) else Decimal(dn_qty)
                if dn_total_in_base > Decimal("0"):
                    order_equiv_qty = (
                        Decimal(dn_fulfill_qty) * (dn_stock_qty / dn_total_in_base)
                    ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                else:
                    order_equiv_qty = min(batch_qty, Decimal(o_item.quantity))
            else:
                order_equiv_qty = min(batch_qty, Decimal(o_item.quantity))

            if order_equiv_qty <= Decimal("0"):
                order_equiv_qty = batch_qty

            ratio = batch_qty / order_equiv_qty if order_equiv_qty > Decimal("0") else Decimal("1")
            balance = balances[item_id].get(batch_id)
            if balance is None:
                balances[item_id][batch_id] = ReturnBatchBalance(
                    warehouse_id=warehouse_id,
                    remaining_qty=order_equiv_qty,
                    stock_ratio=ratio,
                )
            else:
                total_stock_equiv = balance.remaining_qty * balance.stock_ratio + batch_qty
                balance.remaining_qty += order_equiv_qty
                if balance.remaining_qty > Decimal("0"):
                    balance.stock_ratio = total_stock_equiv / balance.remaining_qty

        physical = (SalesReturnItem.return_type == ReturnType.RETURN_AND_REFUND.value) | (
            SalesReturnItem.return_type.is_(None)
        )
        active = (SalesReturnNote.deleted_at == DELETED_AT_ZERO) & (
            (SalesReturnNote.status != ReturnStatus.REJECTED.value)
            | SalesReturnNote.status.is_(None)
        )
        history = db.session.execute(
            select(
                SalesReturnItem.order_item_id,
                SalesReturnItem.batch_id,
                SalesReturnItem.return_type,
                func.sum(SalesReturnItem.return_qty),
            )
            .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
            .where(
                SalesReturnItem.order_item_id.in_(order_items),
                SalesReturnNote.order_id == order_id,
                active | (physical & (SalesReturnItem.actual_qty > 0)),
            )
            .group_by(
                SalesReturnItem.order_item_id,
                SalesReturnItem.batch_id,
                SalesReturnItem.return_type,
            )
        )
        returned: dict[int, Decimal] = defaultdict(Decimal)
        refund_only_qty: dict[int, Decimal] = defaultdict(Decimal)
        unassigned: dict[int, Decimal] = defaultdict(Decimal)
        for item_id, batch_id, return_type, quantity in history:
            returned[item_id] += quantity
            if return_type in (None, ReturnType.RETURN_AND_REFUND):
                balance = balances[item_id].get(batch_id)
                matched = balance.take(quantity) if balance else Decimal("0")
                unassigned[item_id] += quantity - matched
            else:
                refund_only_qty[item_id] += quantity

        # Older returns could all be posted against the first batch. Reserve their
        # overflow against the remaining allocations without rewriting stock history.
        for item_id, remaining in unassigned.items():
            for balance in balances[item_id].values():
                if not remaining:
                    break
                remaining -= balance.take(remaining)
        return returned, balances, refund_only_qty

    @transactional
    def create_sales_return(
        self,
        *,
        payload: SalesReturnCreateSchema,
        operator_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        ret_fingerprint = payload.model_dump(mode="json")
        ret_fingerprint.pop("idempotency_key", None)
        ret_request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="sales_return_create",
            fingerprint_payload=ret_fingerprint,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key = ""
        is_explicit_idem = False
        if explicit_idem_key or payload.auto_store:
            idem_key, existing_ret_id, is_explicit_idem = IdempotencyService.check_key(
                biz_type="sales_return_create",
                explicit_key=explicit_idem_key,
                fingerprint_payload=ret_fingerprint,
                conflict_label="销售退货",
            )
            if explicit_idem_key and existing_ret_id is not None:
                if not IdempotencyService.fingerprint_matches(
                    biz_type="sales_return_create",
                    effective_key=idem_key,
                    expected_fingerprint=ret_request_fingerprint,
                ):
                    raise ConflictError(
                        f"销售退货幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                    )
                replay_ret = self.get_return_detail(
                    return_id=int(existing_ret_id),
                    ctx=ctx,
                )
                replay_ret["idempotent_replay"] = True
                return replay_ret

        distinct_return_types = {req.return_type for req in payload.items}
        if len(distinct_return_types) > 1:
            raise BusinessError(
                "同一张退货单禁止混填「退货退款(RETURN_AND_REFUND)」与「仅退款(REFUND_ONLY)」明细，"
                "请分别拆单提交以确保仓库入库与财务审批边界清晰"
            )

        order = self._get_order_checked(
            order_id=payload.order_id, ctx=ctx, for_update=True
        )
        if order.customer_id is None:
            raise BusinessError("原订单未绑定客户，无法创建退货单")
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能创建退货单")
        if payload.warehouse_id > 0:
            self._validate_delivery_targets(
                warehouse_ids={payload.warehouse_id},
                supplier_ids=set(),
            )
        # 创建即质检入库会直接增加/锁定库存，属于仓库执行动作，销售线需走申请由仓管入库。
        if payload.auto_store and any(
            req.return_type == ReturnType.RETURN_AND_REFUND for req in payload.items
        ):
            self._assert_stock_execution_perm(ctx, "退货创建即质检入库")

        order_items = {
            item.id: item
            for item in db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        returned_map, balances, _refund_only_map = self._load_return_balances(
            order_id=order.id, order_items=order_items
        )
        # 实物退货上限同时受两重约束：
        # 1) 不得超过已发货且未实物退回的数量 sum(bal.remaining_qty)
        # 2) 不得超过订单剩余可退总量 (order_qty - all_returned_qty)，从而支持“部分发货 + 未发部分仅退款 + 已发部分退货”
        returnable_remaining: dict[int, Decimal] = {
            item_id: max(
                min(
                    sum((bal.remaining_qty for bal in item_balances.values()), Decimal("0")),
                    max(
                        Decimal(order_items[item_id].quantity) - returned_map.get(item_id, Decimal("0")),
                        Decimal("0"),
                    ),
                ),
                Decimal("0"),
            )
            for item_id, item_balances in balances.items()
        }

        return_plan: dict[int, list[tuple[int | None, int, Decimal, Decimal]]] = {}
        warehouses: set[int] = set()
        # Reserve explicitly identified batches before allocating unspecified quantities.
        for index, request in sorted(
            enumerate(payload.items), key=lambda entry: entry[1].batch_id is None
        ):
            item = order_items.get(request.order_item_id)
            if item is None:
                raise NotFoundError(f"原订单明细 {request.order_item_id} 不存在")
            already_returned = returned_map.get(item.id, Decimal("0"))
            if request.return_type == ReturnType.REFUND_ONLY:
                if (
                    Decimal(item.unit_price or Decimal("0")) <= Decimal("0")
                    or Decimal(item.total_price or Decimal("0")) <= Decimal("0")
                ):
                    raise BusinessError(
                        f"订单明细 {item.id}（{item.line_type or 'GIFT'}）成交金额为 0 元，"
                        "不支持「仅退款不退货(REFUND_ONLY)」；未发赠品请取消或修改订单，已发赠品请走实物退货"
                    )
                # 仅退款不退实物，允许未发货订单按“下单量 - 已退量”申请仅退款
                cap_qty = max(Decimal(item.quantity) - already_returned, Decimal("0"))
                if request.return_qty > cap_qty:
                    raise BusinessError(
                        f"仅退款数量超出可退上限（已退 {already_returned}，"
                        f"本次可退上限 {cap_qty}，订单数量 {item.quantity}）"
                    )
                returned_map[item.id] = already_returned + request.return_qty
                returnable_remaining[item.id] = max(
                    min(
                        returnable_remaining.get(item.id, Decimal("0")),
                        max(Decimal(item.quantity) - returned_map[item.id], Decimal("0")),
                    ),
                    Decimal("0"),
                )
                return_plan[index] = [
                    (request.batch_id, payload.warehouse_id, request.return_qty, Decimal("0.0000"))
                ]
                continue

            cap_qty = returnable_remaining.get(item.id, Decimal("0"))
            if request.return_qty > cap_qty:
                raise BusinessError(
                    f"退货数量超出已发货未退数量（已退 {already_returned}，"
                    f"本次可退上限 {cap_qty}，订单数量 {item.quantity}）"
                )
            returned_map[item.id] = already_returned + request.return_qty
            returnable_remaining[item.id] = cap_qty - request.return_qty

            slices: list[tuple[int | None, int, Decimal, Decimal]] = []
            remaining = request.return_qty
            for batch_id, balance in balances.get(item.id, {}).items():
                if request.batch_id is not None and batch_id != request.batch_id:
                    continue
                if payload.warehouse_id and balance.warehouse_id != payload.warehouse_id:
                    continue
                taken = balance.take(remaining)
                if taken:
                    restock_qty = (taken * balance.stock_ratio).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    slices.append((batch_id, balance.warehouse_id, taken, restock_qty))
                    warehouses.add(balance.warehouse_id)
                    remaining -= taken
                if not remaining:
                    break
            if remaining:
                raise BusinessError(
                    f"订单明细 {item.id} 的原发货批次可退数量不足（尚缺 {remaining}），请核对仓库和批次"
                )
            return_plan[index] = slices

        note_warehouse_id = payload.warehouse_id
        if not note_warehouse_id and len(warehouses) == 1:
            note_warehouse_id = next(iter(warehouses))

        try:
            return_inbound_no = self.inventory_service.next_inbound_no(
                inbound_type=InboundType.TH,
                warehouse_id=note_warehouse_id,
                commit=False,
            )
            has_physical_return = any(
                req.return_type == ReturnType.RETURN_AND_REFUND for req in payload.items
            )
            initial_status = (
                ReturnStatus.STORED.value
                if (payload.auto_store and has_physical_return)
                else ReturnStatus.APPLY.value
            )
            sr_note = SalesReturnNote(
                warehouse_id=note_warehouse_id,
                shop_id=order.shop_id,
                return_no=return_inbound_no,
                order_id=order.id,
                customer_id=order.customer_id,
                status=initial_status,
                logistics_company=payload.logistics_company,
                tracking_no=payload.tracking_no,
                return_reason=payload.return_reason,
                remark=payload.remark,
            )
            db.session.add(sr_note)
            db.session.flush()

            rem_by_oi_batch, rem_by_oi = (
                self._load_remaining_restock_stock(
                    order_id=order.id,
                    order_item_ids=list(order_items.keys()),
                )
                if payload.auto_store
                else ({}, {})
            )
            planned_entries: list[tuple[int, Any, int | None, int, Decimal, Decimal]] = []
            for index, request in enumerate(payload.items):
                for batch_id, warehouse_id, quantity, restock_qty in return_plan[index]:
                    planned_entries.append(
                        (index, request, batch_id, warehouse_id, quantity, restock_qty)
                    )

            restock_results: dict[int, tuple[Decimal, int]] = {}
            if payload.auto_store:
                for entry_idx, (_index, request, batch_id, _warehouse_id, _quantity, restock_qty) in sorted(
                    enumerate(planned_entries),
                    key=lambda pair: (
                        int(pair[1][2]) if pair[1][2] is not None else 0,
                        pair[0],
                    ),
                ):
                    item_quality_status = int(request.quality_status)
                    if (
                        request.return_type != ReturnType.RETURN_AND_REFUND
                        or batch_id is None
                    ):
                        restock_results[entry_idx] = (Decimal("0.0000"), item_quality_status)
                        continue
                    oi_id = int(request.order_item_id)
                    bid = int(batch_id)
                    cap_stock = min(
                        rem_by_oi_batch.get((oi_id, bid), Decimal("0.0000")),
                        rem_by_oi.get(oi_id, Decimal("0.0000")),
                    )
                    effective_restock = min(restock_qty, cap_stock).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    if effective_restock > Decimal("0.0000"):
                        target_batch = self.inventory_service.restock_from_return(
                            batch_id=bid,
                            qty=effective_restock,
                            quality_status=request.quality_status,
                            return_id=sr_note.id,
                            inbound_no=return_inbound_no,
                            operator_id=operator_id,
                            commit=False,
                        )
                        rem_by_oi_batch[(oi_id, bid)] = max(
                            rem_by_oi_batch.get((oi_id, bid), Decimal("0.0000")) - effective_restock,
                            Decimal("0.0000"),
                        )
                        rem_by_oi[oi_id] = max(
                            rem_by_oi.get(oi_id, Decimal("0.0000")) - effective_restock,
                            Decimal("0.0000"),
                        )
                        if target_batch is not None and target_batch.batch_no.endswith("-EXPIRED"):
                            item_quality_status = int(QualityStatus.EXPIRED_QUARANTINE)
                    restock_results[entry_idx] = (effective_restock, item_quality_status)

            sr_items: list[SalesReturnItem] = []
            for entry_idx, (_index, request, batch_id, warehouse_id, quantity, _restock_qty) in enumerate(planned_entries):
                actual_qty, item_quality_status = restock_results.get(
                    entry_idx, (Decimal("0.0000"), int(request.quality_status))
                )
                item = SalesReturnItem(
                    warehouse_id=warehouse_id,
                    return_id=sr_note.id,
                    order_item_id=request.order_item_id,
                    batch_id=batch_id,
                    return_qty=quantity,
                    actual_qty=actual_qty,
                    return_type=int(request.return_type),
                    quality_status=item_quality_status,
                )
                db.session.add(item)
                sr_items.append(item)

            db.session.flush()
            credit_memo = None
            if initial_status == ReturnStatus.STORED.value:
                from app.services.finance_service import FinanceService

                credit_memo = FinanceService().issue_credit_memo_for_return(
                    order=order,
                    sr_note=sr_note,
                    operator_id=operator_id if operator_id is not None else (ctx.employee_id if ctx else None),
                    commit=False,
                )

            AuthService.record_audit(
                operator_id=operator_id if operator_id is not None else (ctx.employee_id if ctx else None),
                module="fulfillment",
                action="sales_return",
                biz_id=sr_note.id,
                detail={
                    "return_no": sr_note.return_no,
                    "order_id": order.id,
                    "order_no": order.order_no,
                    "item_count": len(sr_items),
                    "items": [
                        {
                            "order_item_id": int(si.order_item_id),
                            "sku_id": int(order_items[int(si.order_item_id)].sku_id)
                            if int(si.order_item_id) in order_items
                            else None,
                            "line_type": str(
                                order_items[int(si.order_item_id)].line_type
                                or OrderItemType.NORMAL.value
                            )
                            if int(si.order_item_id) in order_items
                            else OrderItemType.NORMAL.value,
                            "return_qty": str(si.return_qty),
                            "return_type": int(si.return_type or 0),
                            "quality_status": int(si.quality_status or 0),
                        }
                        for si in sr_items
                    ],
                    "credit_memo_no": credit_memo.refund_no if credit_memo else None,
                },
            )
            if idem_key:
                IdempotencyService.record_key(
                    biz_type="sales_return_create",
                    effective_key=idem_key,
                    biz_id=sr_note.id,
                    is_explicit=is_explicit_idem,
                    conflict_label="销售退货幂等键",
                    request_fingerprint=ret_request_fingerprint,
                )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        data = sr_note.to_dict()
        data["items"] = [i.to_dict() for i in sr_items]
        if credit_memo is not None:
            data["credit_memo"] = credit_memo.to_dict()
        return data

    def list_returns(
        self,
        *,
        query: SalesReturnQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(SalesReturnNote).where(
            SalesReturnNote.deleted_at == DELETED_AT_ZERO,
        )
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope != "COMPANY":
            if ctx.data_scope == "SHOP":
                stmt = stmt.where(
                    SalesReturnNote.shop_id.in_(ctx.shop_ids)
                    if ctx.shop_ids
                    else SalesReturnNote.id == -1
                )
            elif ctx.data_scope == "SELF":
                if ctx.employee_id is None:
                    stmt = stmt.where(SalesReturnNote.id == -1)
                else:
                    own_orders = select(OrderInfo.id).where(
                        OrderInfo.employee_id == ctx.employee_id,
                        OrderInfo.deleted_at == DELETED_AT_ZERO,
                    )
                    stmt = stmt.where(SalesReturnNote.order_id.in_(own_orders))
        if query.order_id is not None:
            stmt = stmt.where(SalesReturnNote.order_id == query.order_id)
        if query.customer_id is not None:
            stmt = stmt.where(SalesReturnNote.customer_id == query.customer_id)
        if query.status:
            stmt = stmt.where(SalesReturnNote.status == query.status)
        if query.keyword:
            like = escape_like(query.keyword)
            stmt = stmt.where(
                SalesReturnNote.return_no.ilike(like, escape="\\") | SalesReturnNote.tracking_no.ilike(like, escape="\\")
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(SalesReturnNote.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        enriched = self._enrich_entity_names(rows=[r.to_dict() for r in rows])
        if enriched:
            ret_ids = [int(r["id"]) for r in enriched]
            order_ids = {int(r["order_id"]) for r in enriched if r.get("order_id")}
            order_no_map: dict[int, str] = {}
            if order_ids:
                order_no_map = {
                    int(oid): str(ono or "")
                    for oid, ono in db.session.execute(
                        select(OrderInfo.id, OrderInfo.order_no).where(OrderInfo.id.in_(order_ids))
                    ).all()
                }
            item_type_rows = db.session.execute(
                select(SalesReturnItem.return_id, SalesReturnItem.return_type).where(
                    SalesReturnItem.return_id.in_(ret_ids),
                )
            ).all()
            types_by_return: dict[int, list[int]] = {}
            for rid, rtype in item_type_rows:
                types_by_return.setdefault(int(rid), []).append(int(rtype or 0))
            for row in enriched:
                row["order_no"] = order_no_map.get(int(row["order_id"]), "") if row.get("order_id") else ""
                types = types_by_return.get(int(row["id"]), [])
                row["is_refund_only"] = bool(types) and all(
                    t == int(ReturnType.REFUND_ONLY) for t in types
                )
        return enriched, total

    def get_return_detail(
        self,
        *,
        return_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        note = db.session.scalars(
            select(SalesReturnNote).where(
                SalesReturnNote.id == return_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if note is None:
            raise NotFoundError("退货单不存在")
        self._assert_order_linked_scope(
            order_id=note.order_id,
            shop_id=note.shop_id,
            ctx=ctx,
        )
        items = list(
            db.session.scalars(
                select(SalesReturnItem).where(
                    SalesReturnItem.return_id == note.id,
                )
            ).all()
        )
        data = self._enrich_entity_names(rows=[note.to_dict()])[0]
        order_no = db.session.scalar(
            select(OrderInfo.order_no).where(OrderInfo.id == note.order_id)
        )
        data["order_no"] = str(order_no or "")

        oi_ids = {int(i.order_item_id) for i in items}
        oi_map: dict[int, tuple[int, str]] = {}
        if oi_ids:
            for oi_id, sku_id, oi_unit in db.session.execute(
                select(OrderItem.id, OrderItem.sku_id, OrderItem.unit).where(
                    OrderItem.id.in_(oi_ids)
                )
            ).all():
                oi_map[int(oi_id)] = (int(sku_id), str(oi_unit or ""))
        sku_meta = self._load_sku_meta(sku_ids={v[0] for v in oi_map.values()})
        batch_ids = {int(i.batch_id) for i in items if i.batch_id is not None}
        batch_no_map: dict[int, str] = {}
        if batch_ids:
            batch_no_map = {
                int(bid): str(bno or "")
                for bid, bno in db.session.execute(
                    select(InventoryBatch.id, InventoryBatch.batch_no).where(
                        InventoryBatch.id.in_(batch_ids)
                    )
                ).all()
            }

        enriched_items: list[dict[str, Any]] = []
        for it in items:
            row = it.to_dict()
            sku_id_val, oi_unit = oi_map.get(int(it.order_item_id), (0, ""))
            meta = sku_meta.get(sku_id_val, {})
            row["sku_id"] = sku_id_val or None
            row["sku_code"] = meta.get("sku_code", "")
            row["product_name"] = meta.get("product_name", "")
            row["package_size"] = meta.get("package_size", "")
            row["unit"] = oi_unit or meta.get("base_unit", "")
            row["batch_no"] = batch_no_map.get(int(it.batch_id), "") if it.batch_id is not None else ""
            enriched_items.append(row)
        data["items"] = enriched_items
        data["is_refund_only"] = bool(items) and all(
            int(it.return_type or 0) == int(ReturnType.REFUND_ONLY) for it in items
        )

        dispositions = db.session.scalars(
            select(SalesReturnDisposition)
            .where(SalesReturnDisposition.return_id == note.id)
            .order_by(SalesReturnDisposition.id.asc())
        ).all()
        data["dispositions"] = [d.to_dict() for d in dispositions]
        return data

    _RETURN_TRANSITIONS: dict[str, set[str]] = {
        ReturnStatus.APPLY.value: {
            ReturnStatus.RECEIVED.value,
            ReturnStatus.STORED.value,
            ReturnStatus.REJECTED.value,
        },
        ReturnStatus.RECEIVED.value: {
            ReturnStatus.STORED.value,
            ReturnStatus.REJECTED.value,
        },
        ReturnStatus.STORED.value: {
            ReturnStatus.REFUNDED.value,
        },
        ReturnStatus.REFUNDED.value: set(),
        ReturnStatus.REJECTED.value: set(),
    }

    _SAMPLE_TRANSITIONS: dict[str, set[str]] = {
        SampleStatus.INIT.value: {
            SampleStatus.PROCESSING.value,
            SampleStatus.SHIPPED.value,
            SampleStatus.CANCELLED.value,
        },
        SampleStatus.PROCESSING.value: {
            SampleStatus.SHIPPED.value,
            SampleStatus.CANCELLED.value,
        },
        SampleStatus.SHIPPED.value: {
            SampleStatus.FINISHED.value,
            SampleStatus.CANCELLED.value,
        },
        SampleStatus.FINISHED.value: set(),
        SampleStatus.CANCELLED.value: set(),
    }

    @transactional
    def update_return_status(
        self,
        *,
        return_id: int,
        payload: SalesReturnStatusUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        note_conds = (
            SalesReturnNote.id == return_id,
            SalesReturnNote.deleted_at == DELETED_AT_ZERO,
        )
        # 统一加锁顺序：先锁 OrderInfo 再锁 SalesReturnNote，与 FinanceService.record_refund 保持一致以防止并发竞态和死锁
        note_order_id = db.session.scalar(select(SalesReturnNote.order_id).where(*note_conds))
        if note_order_id is None:
            raise NotFoundError("退货单不存在")
        order = self._get_order_checked(
            order_id=int(note_order_id), ctx=ctx, for_update=True
        )
        stmt = select(SalesReturnNote).where(*note_conds).execution_options(populate_existing=True)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(SalesReturnNote)
                .where(*note_conds)
                .values(updated_at=SalesReturnNote.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        note = db.session.scalars(stmt).first()
        if note is None:
            raise NotFoundError("退货单不存在")
        self._assert_order_linked_scope(
            order_id=note.order_id,
            shop_id=note.shop_id,
            ctx=ctx,
        )
        target_status = payload.status.value
        if payload.dispositions and target_status != ReturnStatus.STORED.value:
            raise BusinessError("质检处置明细(dispositions)仅允许在质检入库(STORED)时提交")
        return_item_types = db.session.scalars(
            select(SalesReturnItem.return_type).where(
                SalesReturnItem.return_id == note.id
            )
        ).all()
        is_refund_only_return = bool(return_item_types) and all(
            int(rt or 0) == int(ReturnType.REFUND_ONLY)
            for rt in return_item_types
        )
        if is_refund_only_return and target_status in {
            ReturnStatus.RECEIVED.value,
            ReturnStatus.STORED.value,
        }:
            raise BusinessError(
                "仅退款不退货(REFUND_ONLY)的退货单没有实物签收/入库环节，"
                "请直接推进为已退款(REFUNDED)"
            )
        # 质检入库（含良品/隔离/报废 disposition 与库存回补）是仓库执行动作；
        # 销售线可推进申请/签收跟进，但 STORED 必须由仓管/管理员操作。
        if target_status == ReturnStatus.STORED.value:
            self._assert_stock_execution_perm(ctx, "退货质检入库")
        credit_memo = None
        status_already_updated = False
        inspection_dispositions = None
        if target_status != note.status:
            allowed = set(self._RETURN_TRANSITIONS.get(note.status, set()))
            if (
                is_refund_only_return
                and note.status == ReturnStatus.APPLY.value
                and target_status == ReturnStatus.REFUNDED.value
            ):
                # 仅退款不退货：无实物环节，足额退款后允许 APPLY 直接关闭为 REFUNDED
                allowed.add(ReturnStatus.REFUNDED.value)
            if target_status not in allowed:
                raise BusinessError(f"退货单当前状态({note.status})不允许直接变更为 {target_status}")
            if target_status == ReturnStatus.STORED.value and note.status in {
                ReturnStatus.APPLY.value,
                ReturnStatus.RECEIVED.value,
            }:
                # 严格两步入库：仅在质检通过并转为 STORED 时执行库存回补（按 actual_qty==0 保证幂等防双倍回库）
                sr_items = list(
                    db.session.scalars(
                        select(SalesReturnItem).where(
                            SalesReturnItem.return_id == note.id,
                        )
                    ).all()
                )
                order_items = {
                    oi.id: oi
                    for oi in db.session.scalars(
                        select(OrderItem).where(
                            OrderItem.order_id == note.order_id,
                            OrderItem.deleted_at == DELETED_AT_ZERO,
                        )
                    ).all()
                }
                batch_ids = {int(it.batch_id) for it in sr_items if it.batch_id is not None}
                batch_sku_map: dict[int, dict[str, Any]] = {}
                if batch_ids:
                    for bid, b_sku_id, b_base, b_aux, b_conv in db.session.execute(
                        select(
                            InventoryBatch.id,
                            InventoryBatch.sku_id,
                            ProductSku.base_unit,
                            ProductSku.aux_unit,
                            ProductSku.unit_conversion,
                        )
                        .outerjoin(ProductSku, ProductSku.id == InventoryBatch.sku_id)
                        .where(
                            InventoryBatch.id.in_(batch_ids),
                        )
                    ).all():
                        batch_sku_map[int(bid)] = {
                            "sku_id": int(b_sku_id) if b_sku_id is not None else None,
                            "base_unit": str(b_base or ""),
                            "aux_unit": str(b_aux or ""),
                            "unit_conversion": Decimal(b_conv) if b_conv is not None else Decimal("1.0000"),
                        }
                # Load weighted OrderItemBatch / DeliveryItem ratio for custom-spec substituted shipments
                alloc_ratio_acc: dict[tuple[int, int], tuple[Decimal, Decimal]] = {}
                for oi_id, bid, raw_b_qty, dn_qty, dn_unit, dn_fulfill in db.session.execute(
                    select(
                        OrderItemBatch.order_item_id,
                        OrderItemBatch.batch_id,
                        OrderItemBatch.quantity,
                        DeliveryItem.quantity,
                        DeliveryItem.unit,
                        DeliveryItem.order_fulfill_qty,
                    )
                    .outerjoin(
                        DeliveryItem,
                        (DeliveryItem.id == OrderItemBatch.delivery_item_id)
                    )
                    .outerjoin(
                        DeliveryNote,
                        (DeliveryNote.id == DeliveryItem.delivery_id)
                    )
                    .where(
                        OrderItemBatch.order_item_id.in_(list(order_items.keys()))
                        if order_items
                        else False,
                        DeliveryItem.id.is_(None) | (DeliveryNote.deleted_at == DELETED_AT_ZERO),
                    )
                ).all():
                    if bid is not None and dn_fulfill is not None and Decimal(dn_fulfill) > Decimal("0"):
                        b_meta = batch_sku_map.get(int(bid), {})
                        try:
                            dn_in_base = try_sku_unit_convert(
                                Decimal(dn_qty or 0),
                                dn_unit,
                                b_meta.get("base_unit", ""),
                                base_unit=b_meta.get("base_unit", ""),
                                aux_unit=b_meta.get("aux_unit", ""),
                                unit_conversion=b_meta.get("unit_conversion"),
                            )
                        except BusinessError:
                            dn_in_base = None
                        base_denom = dn_in_base if (dn_in_base and dn_in_base > Decimal("0")) else Decimal(dn_qty or 0)
                        if base_denom > Decimal("0") and Decimal(raw_b_qty or 0) > Decimal("0"):
                            order_equiv = Decimal(dn_fulfill) * (Decimal(raw_b_qty) / base_denom)
                            if order_equiv > Decimal("0"):
                                key = (int(oi_id), int(bid))
                                prev_raw, prev_eq = alloc_ratio_acc.get(key, (Decimal("0"), Decimal("0")))
                                alloc_ratio_acc[key] = (prev_raw + Decimal(raw_b_qty), prev_eq + order_equiv)
                alloc_ratio_map: dict[tuple[int, int], Decimal] = {
                    k: (raw_sum / eq_sum)
                    for k, (raw_sum, eq_sum) in alloc_ratio_acc.items()
                    if eq_sum > Decimal("0")
                }

                rem_by_oi_batch, rem_by_oi = self._load_remaining_restock_stock(
                    order_id=note.order_id,
                    order_item_ids=list(order_items.keys()),
                )

                inspection_dispositions = getattr(payload, "dispositions", None)
                if inspection_dispositions:
                    self._apply_return_dispositions(
                        note=note,
                        sr_items=sr_items,
                        order_items=order_items,
                        dispositions=inspection_dispositions,
                        batch_sku_map=batch_sku_map,
                        alloc_ratio_map=alloc_ratio_map,
                        rem_by_oi_batch=rem_by_oi_batch,
                        rem_by_oi=rem_by_oi,
                        operator_id=ctx.employee_id if ctx else None,
                    )

                for sr_it in sorted(
                    sr_items, key=lambda it: (int(it.batch_id or 0), int(it.id))
                ):
                    if (
                        int(sr_it.return_type or 0) != int(ReturnType.RETURN_AND_REFUND)
                        or sr_it.batch_id is None
                        or Decimal(sr_it.actual_qty or Decimal("0")) > Decimal("0")
                    ):
                        continue
                    o_item = order_items.get(int(sr_it.order_item_id))
                    raw_restock = self._return_qty_to_stock_qty(
                        o_item=o_item,
                        batch_id=int(sr_it.batch_id),
                        order_qty=Decimal(sr_it.return_qty or Decimal("0")),
                        batch_sku_map=batch_sku_map,
                        alloc_ratio_map=alloc_ratio_map,
                    )
                    oi_id = int(sr_it.order_item_id)
                    bid = int(sr_it.batch_id)
                    cap_stock = min(
                        rem_by_oi_batch.get((oi_id, bid), Decimal("0.0000")),
                        rem_by_oi.get(oi_id, Decimal("0.0000")),
                    )
                    restock_qty = min(raw_restock, cap_stock).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    if restock_qty > Decimal("0.0000"):
                        target_batch = self.inventory_service.restock_from_return(
                            batch_id=bid,
                            qty=restock_qty,
                            quality_status=QualityStatus(int(sr_it.quality_status or 1)),
                            return_id=note.id,
                            inbound_no=note.return_no,
                            operator_id=ctx.employee_id if ctx else None,
                            commit=False,
                        )
                        rem_by_oi_batch[(oi_id, bid)] = max(
                            rem_by_oi_batch.get((oi_id, bid), Decimal("0.0000")) - restock_qty,
                            Decimal("0.0000"),
                        )
                        rem_by_oi[oi_id] = max(
                            rem_by_oi.get(oi_id, Decimal("0.0000")) - restock_qty,
                            Decimal("0.0000"),
                        )
                        if target_batch is not None and target_batch.batch_no.endswith("-EXPIRED"):
                            sr_it.quality_status = int(QualityStatus.EXPIRED_QUARANTINE)
                    sr_it.actual_qty = restock_qty
                note.status = ReturnStatus.STORED.value
                status_already_updated = True
                db.session.flush()
                from app.services.finance_service import FinanceService

                credit_memo = FinanceService().issue_credit_memo_for_return(
                    order=order,
                    sr_note=note,
                    operator_id=ctx.employee_id if ctx else None,
                    commit=False,
                )
            if target_status == ReturnStatus.REJECTED.value:
                linked_refund_amt = Decimal(
                    db.session.scalar(
                        select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                            Refund.return_id == note.id,
                            Refund.status.in_(
                                (
                                    RefundStatus.PENDING.value,
                                    RefundStatus.PROCESSING.value,
                                    RefundStatus.SUCCESS.value,
                                )
                            ),
                        )
                    )
                    or Decimal("0.00")
                )
                if linked_refund_amt > Decimal("0.00"):
                    raise BusinessError(
                        f"该退货单已关联退款记录 ¥{linked_refund_amt:.2f}，禁止驳回"
                    )
                note.status = ReturnStatus.REJECTED.value
                status_already_updated = True
                db.session.flush()
                # 若被驳回的退货单包含仅退款(REFUND_ONLY)明细且原订单因该仅退款被推进为 DELIVERED，
                # 驳回后需重算剩余履约量：未满额则回退为 PARTIAL_DELIVERED/PAID，防止剩余未发数量永久锁死无法发货。
                has_rejected_refund_only = any(
                    int(rt or 0) == int(ReturnType.REFUND_ONLY)
                    for rt in return_item_types
                )
                if has_rejected_refund_only and order.order_status == OrderStatus.DELIVERED.value:
                    o_items = list(
                        db.session.scalars(
                            select(OrderItem).where(
                                OrderItem.order_id == order.id,
                                OrderItem.deleted_at == DELETED_AT_ZERO,
                            )
                        ).all()
                    )
                    if o_items:
                        oi_ids = [int(oi.id) for oi in o_items]
                        shipped_by_item = {
                            int(row[0]): Decimal(row[1] or Decimal("0"))
                            for row in db.session.execute(
                                select(
                                    DeliveryItem.order_item_id,
                                    func.sum(
                                        func.coalesce(
                                            DeliveryItem.order_fulfill_qty,
                                            DeliveryItem.quantity,
                                        )
                                    ),
                                )
                                .join(DeliveryNote, DeliveryNote.id == DeliveryItem.delivery_id)
                                .where(
                                    DeliveryItem.order_item_id.in_(oi_ids),
                                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                                )
                                .group_by(DeliveryItem.order_item_id)
                            ).all()
                        }
                        ro_by_item = {
                            int(row[0]): Decimal(row[1] or Decimal("0"))
                            for row in db.session.execute(
                                select(
                                    SalesReturnItem.order_item_id,
                                    func.coalesce(func.sum(SalesReturnItem.return_qty), Decimal("0")),
                                )
                                .join(SalesReturnNote, SalesReturnNote.id == SalesReturnItem.return_id)
                                .where(
                                    SalesReturnItem.order_item_id.in_(oi_ids),
                                    SalesReturnItem.return_type == int(ReturnType.REFUND_ONLY),
                                    SalesReturnNote.deleted_at == DELETED_AT_ZERO,
                                    SalesReturnNote.status != ReturnStatus.REJECTED.value,
                                )
                                .group_by(SalesReturnItem.order_item_id)
                            ).all()
                        }
                        still_fulfilled = all(
                            shipped_by_item.get(int(oi.id), Decimal("0"))
                            + ro_by_item.get(int(oi.id), Decimal("0"))
                            >= Decimal(oi.quantity)
                            for oi in o_items
                        )
                        if not still_fulfilled:
                            total_shipped_qty = sum(shipped_by_item.values(), Decimal("0"))
                            order.order_status = (
                                OrderStatus.PARTIAL_DELIVERED.value
                                if total_shipped_qty > Decimal("0")
                                else OrderStatus.PAID.value
                            )
            if target_status == ReturnStatus.REFUNDED.value:
                refunded_amount = Decimal(
                    db.session.scalar(
                        select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                            Refund.return_id == note.id,
                            Refund.status == RefundStatus.SUCCESS.value,
                        )
                    )
                    or Decimal("0.00")
                )
                if refunded_amount <= Decimal("0.00"):
                    raise BusinessError("退货单尚无关联的成功退款记录，请先在财务模块登记退款")
                # 可退上限按退货明细 × 成交单价计算；上限为 0（如全赠样/零元单）时只校验存在退款
                from app.services.finance_service import FinanceService

                refundable = FinanceService._return_note_refundable(
                    return_id=note.id
                )
                if refundable > Decimal("0.00") and refunded_amount < refundable:
                    order_total_refunded = Decimal(
                        db.session.scalar(
                            select(func.coalesce(func.sum(Refund.refund_amount), Decimal("0.00"))).where(
                                Refund.order_id == order.id,
                                Refund.status == RefundStatus.SUCCESS.value,
                            )
                        )
                        or Decimal("0.00")
                    )
                    order_payable = Decimal(order.pay_amount or Decimal("0.00"))
                    if not (order_payable > Decimal("0.00") and order_total_refunded >= order_payable):
                        raise BusinessError(
                            f"退货单尚未足额退款：已退 ¥{refunded_amount:.2f}，"
                            f"应退 ¥{refundable:.2f}，不能提前关闭为已退款"
                        )
        if not status_already_updated:
            note.status = target_status
        if payload.remark is not None:
            note.remark = payload.remark
        AuthService.record_audit(
            operator_id=ctx.employee_id if ctx else None,
            module="fulfillment",
            action="update_return_status",
            biz_id=note.id,
            detail={
                "return_no": note.return_no,
                "status": note.status,
                "credit_memo_no": credit_memo.refund_no if credit_memo else None,
            },
        )
        db.session.commit()
        data = note.to_dict()
        if credit_memo is not None:
            data["credit_memo"] = credit_memo.to_dict()
        if inspection_dispositions:
            data["dispositions"] = [
                d.to_dict()
                for d in db.session.scalars(
                    select(SalesReturnDisposition).where(
                        SalesReturnDisposition.return_id == note.id
                    )
                ).all()
            ]
        return data

    @staticmethod
    def _return_qty_to_stock_qty(
        *,
        o_item: OrderItem | None,
        batch_id: int,
        order_qty: Decimal,
        batch_sku_map: dict[int, dict[str, Any]],
        alloc_ratio_map: dict[tuple[int, int], Decimal],
    ) -> Decimal:
        b_meta = batch_sku_map.get(int(batch_id), {})
        qty_dec = Decimal(order_qty or Decimal("0"))
        converted: Decimal | None = None
        batch_sku_id = b_meta.get("sku_id")
        is_substituted_sku = (
            o_item is not None
            and batch_sku_id is not None
            and int(batch_sku_id) != int(o_item.sku_id)
        )
        if o_item is not None and not is_substituted_sku:
            try:
                converted = try_sku_unit_convert(
                    qty_dec,
                    o_item.unit,
                    b_meta.get("base_unit", ""),
                    base_unit=b_meta.get("base_unit", ""),
                    aux_unit=b_meta.get("aux_unit", ""),
                    unit_conversion=b_meta.get("unit_conversion"),
                )
            except BusinessError:
                converted = None
        if converted is None:
            ratio = alloc_ratio_map.get(
                (int(o_item.id) if o_item is not None else 0, int(batch_id)),
                Decimal("1"),
            )
            converted = qty_dec * ratio
        return Decimal(converted).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    def _apply_return_dispositions(
        self,
        *,
        note: SalesReturnNote,
        sr_items: list[SalesReturnItem],
        order_items: dict[int, OrderItem],
        dispositions: list[Any],
        batch_sku_map: dict[int, dict[str, Any]],
        alloc_ratio_map: dict[tuple[int, int], Decimal],
        rem_by_oi_batch: dict[tuple[int, int], Decimal],
        rem_by_oi: dict[int, Decimal],
        operator_id: int | None,
    ) -> None:
        physical_items = sorted(
            [
                it
                for it in sr_items
                if int(it.return_type or 0) == int(ReturnType.RETURN_AND_REFUND)
                and it.batch_id is not None
            ],
            key=lambda it: (int(it.batch_id or 0), int(it.id)),
        )
        physical_by_id = {int(it.id): it for it in physical_items}

        grouped: dict[int, list[Any]] = defaultdict(list)
        grouped_qty: dict[int, Decimal] = defaultdict(lambda: Decimal("0.0000"))
        for disp in dispositions:
            sr_it = physical_by_id.get(int(disp.return_item_id))
            if sr_it is None:
                raise BusinessError(
                    f"质检明细对应的退货行 {disp.return_item_id} 不存在、非实物退货或未关联出库批次"
                )
            qty = Decimal(disp.quantity).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            if qty <= 0:
                raise BusinessError("质检处置数量必须大于 0")
            grouped[int(sr_it.id)].append(disp)
            grouped_qty[int(sr_it.id)] += qty

        for it in physical_items:
            expected = Decimal(it.return_qty).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            actual = grouped_qty.get(int(it.id), Decimal("0.0000"))
            if actual != expected:
                raise BusinessError(
                    f"退货明细 {it.id} 质检处置数量合计 {actual} 与退货数量 {expected} 不一致；"
                    "如有少退或运输损耗，请先调整退货数量，或对差异部分走仅退款"
                )

        quality_rank = {
            int(QualityStatus.GOOD_RESTOCK): 1,
            int(QualityStatus.DEFECT_QUARANTINE): 2,
            int(QualityStatus.EXPIRED_QUARANTINE): 2,
            int(QualityStatus.SCRAP): 3,
        }

        for it in physical_items:
            o_item = order_items.get(int(it.order_item_id))
            oi_id = int(it.order_item_id)
            bid = int(it.batch_id)
            stock_total = Decimal("0.0000")
            worst = int(QualityStatus.GOOD_RESTOCK)
            row_disps = grouped[int(it.id)]
            total_order_qty = Decimal(it.return_qty).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            raw_row_stock = self._return_qty_to_stock_qty(
                o_item=o_item,
                batch_id=bid,
                order_qty=total_order_qty,
                batch_sku_map=batch_sku_map,
                alloc_ratio_map=alloc_ratio_map,
            )
            cap_stock = min(
                rem_by_oi_batch.get((oi_id, bid), Decimal("0.0000")),
                rem_by_oi.get(oi_id, Decimal("0.0000")),
            )
            row_total_stock = min(raw_row_stock, cap_stock).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            cum_order_qty = Decimal("0.0000")

            for disp_idx, disp in enumerate(row_disps):
                order_qty = Decimal(disp.quantity).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP
                )
                cum_order_qty += order_qty
                if disp_idx == len(row_disps) - 1:
                    target_cum_stock = row_total_stock
                elif total_order_qty > Decimal("0.0000"):
                    target_cum_stock = min(
                        (row_total_stock * cum_order_qty / total_order_qty).quantize(
                            Decimal("0.0001"), rounding=ROUND_HALF_UP
                        ),
                        row_total_stock,
                    )
                else:
                    target_cum_stock = Decimal("0.0000")
                stock_qty = max(
                    (target_cum_stock - stock_total).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    ),
                    Decimal("0.0000"),
                )

                target_batch = None
                if stock_qty > Decimal("0.0000"):
                    target_batch = self.inventory_service.restock_from_return(
                        batch_id=bid,
                        qty=stock_qty,
                        quality_status=QualityStatus(int(disp.quality_status)),
                        return_id=note.id,
                        inbound_no=note.return_no,
                        operator_id=operator_id,
                        commit=False,
                    )
                effective_quality = int(disp.quality_status)
                if target_batch is not None and str(target_batch.batch_no or "").endswith(
                    "-EXPIRED"
                ):
                    effective_quality = int(QualityStatus.EXPIRED_QUARANTINE)

                stock_total += stock_qty
                if quality_rank.get(effective_quality, 1) > quality_rank.get(worst, 1):
                    worst = effective_quality

                db.session.add(
                    SalesReturnDisposition(
                        return_id=note.id,
                        return_item_id=int(it.id),
                        order_item_id=oi_id,
                        warehouse_id=int(it.warehouse_id or note.warehouse_id or 0),
                        batch_id=bid,
                        quality_status=effective_quality,
                        order_qty=order_qty,
                        stock_qty=stock_qty,
                        target_batch_id=getattr(target_batch, "id", None),
                        remark=str(disp.remark or "")[:255],
                        operator_id=operator_id,
                    )
                )

            rem_by_oi_batch[(oi_id, bid)] = max(
                rem_by_oi_batch.get((oi_id, bid), Decimal("0.0000")) - stock_total,
                Decimal("0.0000"),
            )
            rem_by_oi[oi_id] = max(
                rem_by_oi.get(oi_id, Decimal("0.0000")) - stock_total,
                Decimal("0.0000"),
            )
            it.actual_qty = stock_total.quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
            it.quality_status = worst

    # --- Sample Orders (`sample_order`, `sample_item`) ---

    def _enrich_sample_orders(
        self,
        *,
        samples: list[SampleOrder],
    ) -> list[dict[str, Any]]:
        """Attach shop/customer/employee names and full SKU-enriched sample items."""
        if not samples:
            return []

        rows = self._enrich_entity_names(
            rows=[s.to_dict() for s in samples],
        )
        sample_ids = [s.id for s in samples]
        sample_items = list(
            db.session.scalars(
                select(SampleItem)
                .where(
                    SampleItem.sample_order_id.in_(sample_ids),
                )
                .order_by(SampleItem.id.asc())
            ).all()
        )

        sku_ids = {it.sku_id for it in sample_items if it.sku_id}
        sku_meta: dict[int, dict[str, Any]] = {}
        if sku_ids:
            sku_rows = db.session.execute(
                select(
                    ProductSku.id,
                    ProductSku.sku_code,
                    ProductSku.package_size,
                    ProductSku.base_unit,
                    Product.product_name,
                )
                .join(Product, Product.id == ProductSku.product_id)
                .where(ProductSku.id.in_(sku_ids))
            ).all()
            for sku_id, sku_code, package_size, base_unit, product_name in sku_rows:
                sku_meta[int(sku_id)] = {
                    "sku_code": sku_code or "",
                    "package_size": package_size or "",
                    "base_unit": base_unit or "",
                    "product_name": product_name or "",
                }

        items_by_order: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for it in sample_items:
            item_dict = it.to_dict()
            meta = sku_meta.get(it.sku_id, {})
            item_dict["sku_code"] = meta.get("sku_code", "")
            item_dict["product_name"] = meta.get("product_name", "")
            item_dict["package_size"] = meta.get("package_size", "")
            item_dict["base_unit"] = meta.get("base_unit", "")
            items_by_order[it.sample_order_id].append(item_dict)

        wh_ids = {int(s.warehouse_id) for s in samples if s.warehouse_id and int(s.warehouse_id) > 0}
        wh_map: dict[int, str] = {}
        if wh_ids:
            wh_map = {
                int(wid): str(wname or "")
                for wid, wname in db.session.execute(
                    select(Warehouse.id, Warehouse.warehouse_name).where(Warehouse.id.in_(wh_ids))
                ).all()
            }

        for row in rows:
            order_items = items_by_order.get(row["id"], [])
            row["items"] = order_items
            row["item_count"] = len(order_items)
            wid = int(row.get("warehouse_id") or 0)
            row["warehouse_name"] = wh_map.get(wid, "") if wid > 0 else ""
        return rows

    @transactional
    def create_sample_order(
        self,
        *,
        payload: SampleOrderCreateSchema,
        operator_employee_id: int | None = None,
        ctx: RequestContext | None = None,
        allow_auto_ship: bool = True,
    ) -> dict[str, Any]:
        sample_fingerprint = payload.model_dump(mode="json")
        sample_fingerprint.pop("idempotency_key", None)
        sample_request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="sample_order_create",
            fingerprint_payload=sample_fingerprint,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key, existing_sample_id, is_explicit_idem = IdempotencyService.check_key(
            biz_type="sample_order_create",
            explicit_key=explicit_idem_key,
            fingerprint_payload=sample_fingerprint,
            conflict_label="打样单创建",
        )
        if explicit_idem_key and existing_sample_id is not None:
            if not IdempotencyService.fingerprint_matches(
                biz_type="sample_order_create",
                effective_key=idem_key,
                expected_fingerprint=sample_request_fingerprint,
            ):
                raise ConflictError(
                    f"打样单幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                )
            replay_sample = self.get_sample_detail(
                sample_id=int(existing_sample_id),
                ctx=ctx,
            )
            replay_sample["idempotent_replay"] = True
            return replay_sample

        shop = db.session.scalars(
            select(Shop).where(
                Shop.id == payload.shop_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if shop is None:
            raise NotFoundError("打样来源店铺不存在或已删除")
        if int(shop.status or 0) != 1:
            raise BusinessError("打样来源店铺已停用，禁止创建打样单")

        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SHOP":
            if payload.shop_id not in set(ctx.shop_ids):
                raise PermissionDeniedError("无权在非管辖店铺创建打样单")
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SELF":
            if ctx.shop_ids and payload.shop_id not in set(ctx.shop_ids):
                raise PermissionDeniedError("无权在非本人负责店铺创建打样单")

        customer = db.session.scalars(
            select(Customer).where(
                Customer.id == payload.customer_id,
                Customer.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if customer is None:
            raise NotFoundError("打样关联客户不存在或已删除")
        if int(customer.status or 0) != 1:
            raise BusinessError("打样关联客户已停用，禁止创建打样单")
        from app.services.customer_service import CustomerService

        CustomerService._assert_customer_owned(customer=customer, ctx=ctx, action_label="寄样")

        effective_employee_id = payload.employee_id or operator_employee_id
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope == "SELF":
            if payload.employee_id is not None and ctx.employee_id is not None and payload.employee_id != ctx.employee_id:
                raise PermissionDeniedError("个人数据权限不允许替其他员工创建打样单")
            effective_employee_id = ctx.employee_id

        if payload.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == payload.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is None:
                raise NotFoundError("指定跟进员工不存在或不属于当前租户")
            if int(emp.status or 0) != 1:
                raise BusinessError("指定跟进员工已停用")
        if payload.warehouse_id > 0:
            self._validate_delivery_targets(
                warehouse_ids={payload.warehouse_id},
                supplier_ids=set(),
            )
        self._validate_delivery_skus(
            sku_ids={int(it.sku_id) for it in payload.items},
        )

        items_fee_sum = sum(
            (Decimal(it.sample_fee or Decimal("0.00")) for it in payload.items),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if items_fee_sum > Decimal("0.00") or payload.sample_fee is None:
            total_sample_fee = items_fee_sum
        else:
            total_sample_fee = Decimal(payload.sample_fee).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        try:
            sample = SampleOrder(
                warehouse_id=payload.warehouse_id,
                shop_id=payload.shop_id,
                sample_no=next_doc_no(prefix=DocPrefix.SAMPLE.value),
                customer_id=payload.customer_id,
                employee_id=effective_employee_id,
                consignee=payload.consignee,
                consignee_phone=payload.consignee_phone,
                consignee_address=payload.consignee_address,
                status=(
                    SampleStatus.SHIPPED.value
                    if (allow_auto_ship and payload.tracking_no)
                    else SampleStatus.INIT.value
                ),
                sample_fee=total_sample_fee,
                shipping_fee=payload.shipping_fee,
                logistics_company=payload.logistics_company,
                tracking_no=payload.tracking_no,
                remark=payload.remark,
            )
            db.session.add(sample)
            db.session.flush()

            for it in payload.items:
                s_item = SampleItem(
                    shop_id=payload.shop_id,
                    sample_order_id=sample.id,
                    sku_id=it.sku_id,
                    batch_id=it.batch_id,
                    quantity=it.quantity,
                    unit=(it.unit or "").strip()[:20],
                    sample_fee=Decimal(it.sample_fee or Decimal("0.00")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    ),
                )
                db.session.add(s_item)

            # 寄出即出库；仅在填写运单号（直接 SHIPPED）时立即扣减
            if sample.status == SampleStatus.SHIPPED.value:
                self._deduct_sample_stock(
                    sample=sample,
                    items=list(payload.items),
                    operator_id=operator_employee_id,
                    ctx=ctx,
                )
            CustomerService.advance_follow_stage_on_business_event(
                customer=customer,
                target_stage=CustomerFollowStage.SAMPLING,
            )
            AuthService.record_audit(
                operator_id=operator_employee_id,
                module="fulfillment",
                action="create_sample",
                biz_id=sample.id,
                detail={
                    "sample_no": sample.sample_no,
                    "customer_id": sample.customer_id,
                    "shop_id": sample.shop_id,
                    "status": sample.status,
                    "sample_fee": str(sample.sample_fee),
                    "items": [
                        {
                            "sku_id": int(it.sku_id),
                            "batch_id": int(it.batch_id) if it.batch_id is not None else None,
                            "quantity": str(it.quantity),
                            "unit": str(it.unit or ""),
                        }
                        for it in payload.items
                    ],
                },
            )
            IdempotencyService.record_key(
                biz_type="sample_order_create",
                effective_key=idem_key,
                biz_id=sample.id,
                is_explicit=is_explicit_idem,
                conflict_label="打样单幂等键",
                request_fingerprint=sample_request_fingerprint,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return self._enrich_sample_orders(samples=[sample])[0]

    def _deduct_sample_stock(
        self,
        *,
        sample: SampleOrder,
        items: list[Any],
        operator_id: int | None,
        ctx: RequestContext | None = None,
    ) -> None:
        """Deduct sample goods from stock using strict unit conversion (metric + aux_unit) and honoring batch_id."""
        self._assert_stock_execution_perm(ctx, "样品实际寄出出库")
        if sample.warehouse_id <= 0:
            raise BusinessError("打样单寄出必须选择出库仓库，否则无法扣减库存")
        smp_sku_meta = self._load_sku_meta(
            sku_ids={int(it.sku_id) for it in items}
        )
        for it in sorted(items, key=lambda x: (int(x.sku_id), int(x.batch_id or 0))):
            meta = smp_sku_meta.get(int(it.sku_id), {})
            deduct_qty = resolve_stock_deduct_qty(
                Decimal(it.quantity),
                it.unit,
                base_unit=meta.get("base_unit", ""),
                aux_unit=meta.get("aux_unit", ""),
                unit_conversion=meta.get("unit_conversion"),
            )
            if it.batch_id is not None:
                self.inventory_service.deduct_specific_batch(
                    warehouse_id=sample.warehouse_id,
                    batch_id=int(it.batch_id),
                    sku_id=int(it.sku_id),
                    qty=deduct_qty,
                    ref_type=InventoryRefType.SAMPLE.value,
                    ref_id=sample.id,
                    operator_id=operator_id,
                    remark=f"打样单 {sample.sample_no}",
                    commit=False,
                )
            else:
                self.inventory_service.deduct_fefo(
                    warehouse_id=sample.warehouse_id,
                    sku_id=int(it.sku_id),
                    qty=deduct_qty,
                    ref_type=InventoryRefType.SAMPLE.value,
                    ref_id=sample.id,
                    operator_id=operator_id,
                    remark=f"打样单 {sample.sample_no}",
                    commit=False,
                )

    def list_samples(
        self,
        *,
        query: SampleQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(SampleOrder).where(
            SampleOrder.deleted_at == DELETED_AT_ZERO,
        )
        if ctx is not None:
            stmt = AuthService.apply_data_scope_filter(
                stmt,
                ctx=ctx,
                employee_col=SampleOrder.employee_id,
                shop_col=SampleOrder.shop_id,
            )
        if query.customer_id is not None:
            stmt = stmt.where(SampleOrder.customer_id == query.customer_id)
        if query.shop_id is not None:
            stmt = stmt.where(SampleOrder.shop_id == query.shop_id)
        if query.employee_id is not None:
            stmt = stmt.where(SampleOrder.employee_id == query.employee_id)
        if query.status:
            stmt = stmt.where(SampleOrder.status == query.status)
        if query.keyword:
            like = escape_like(query.keyword)
            stmt = stmt.where(
                SampleOrder.sample_no.ilike(like, escape="\\") | SampleOrder.tracking_no.ilike(like, escape="\\")
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(SampleOrder.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_sample_orders(samples=rows), total

    def get_sample_detail(
        self,
        *,
        sample_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        sample = db.session.scalars(
            select(SampleOrder).where(
                SampleOrder.id == sample_id,
                SampleOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if sample is None:
            raise NotFoundError("打样单不存在")
        if ctx is not None:
            AuthService.assert_record_in_scope(
                ctx=ctx,
                employee_id=sample.employee_id,
                shop_id=sample.shop_id,
            )
        return self._enrich_sample_orders(samples=[sample])[0]

    @transactional
    def update_sample_status(
        self,
        *,
        sample_id: int,
        payload: SampleStatusUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        smp_conds = (
            SampleOrder.id == sample_id,
            SampleOrder.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(SampleOrder).where(*smp_conds)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(SampleOrder)
                .where(*smp_conds)
                .values(updated_at=SampleOrder.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        sample = db.session.scalars(stmt).first()
        if sample is None:
            raise NotFoundError("打样单不存在")
        if ctx is not None:
            AuthService.assert_record_in_scope(
                ctx=ctx,
                employee_id=sample.employee_id,
                shop_id=sample.shop_id,
            )
        target_status = payload.status.value
        prev_status = sample.status
        if target_status != sample.status:
            allowed = self._SAMPLE_TRANSITIONS.get(sample.status, set())
            if target_status not in allowed:
                raise BusinessError(f"打样单当前状态({sample.status})不允许直接变更为 {target_status}")
        try:
            if (
                payload.warehouse_id is not None
                and payload.warehouse_id > 0
                and prev_status in (SampleStatus.INIT.value, SampleStatus.PROCESSING.value)
            ):
                self._validate_delivery_targets(
                    warehouse_ids={payload.warehouse_id},
                    supplier_ids=set(),
                )
                sample.warehouse_id = payload.warehouse_id
            # 打样寄出即出库，取消则把已扣库存退回原批次
            if target_status == SampleStatus.SHIPPED.value and prev_status != SampleStatus.SHIPPED.value:
                items = list(
                    db.session.scalars(
                        select(SampleItem).where(
                            SampleItem.sample_order_id == sample.id,
                        )
                    ).all()
                )
                self._deduct_sample_stock(
                    sample=sample,
                    items=items,
                    operator_id=ctx.employee_id if ctx else None,
                    ctx=ctx,
                )
            elif target_status == SampleStatus.CANCELLED.value and prev_status == SampleStatus.SHIPPED.value:
                self._assert_stock_execution_perm(ctx, "已寄出样品取消回库")
                self.inventory_service.reverse_sample_outbound(
                    sample_id=sample.id,
                    operator_id=ctx.employee_id if ctx else None,
                    commit=False,
                )

            sample.status = target_status
            if payload.logistics_company is not None:
                sample.logistics_company = payload.logistics_company
            if payload.tracking_no is not None:
                sample.tracking_no = payload.tracking_no
            if payload.remark is not None:
                sample.remark = payload.remark
            AuthService.record_audit(
                operator_id=ctx.employee_id if ctx else None,
                module="fulfillment",
                action="update_sample_status",
                biz_id=sample.id,
                detail={"sample_no": sample.sample_no, "status": sample.status},
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return sample.to_dict()

    def get_sales_performance(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        shop_id: int | None = None,
        entity_id: int | None = None,
        taxpayer_type: str | None = None,
        ctx: RequestContext | None = None,
    ) -> list[dict[str, Any]]:
        filtered_shop_ids: list[int] | None = None
        if entity_id is not None or taxpayer_type:
            shop_stmt = select(Shop.id).where(
                Shop.deleted_at == DELETED_AT_ZERO,
            )
            if entity_id is not None:
                shop_stmt = shop_stmt.where(Shop.entity_id == entity_id)
            if taxpayer_type:
                ent_sq = select(LegalEntity.id).where(
                    LegalEntity.taxpayer_type == taxpayer_type,
                    LegalEntity.deleted_at == DELETED_AT_ZERO,
                )
                shop_stmt = shop_stmt.where(Shop.entity_id.in_(ent_sq))
            filtered_shop_ids = [int(sid) for sid in db.session.scalars(shop_stmt).all()]

        scoped_employee_id: int | None = None
        if ctx is not None and not ctx.is_super_admin:
            effective_scope = ctx.data_scope
            # 无报表/财务查看权限的 COMPANY 角色（如仓管、采购）仅限查看本人业绩，避免泄露全司销售数据
            if effective_scope == "COMPANY" and not (
                ctx.has_permission("report:read") or ctx.has_permission("finance:read")
            ):
                effective_scope = "SELF"
            if effective_scope == "SHOP":
                allowed = set(ctx.shop_ids)
                if filtered_shop_ids is None:
                    filtered_shop_ids = list(allowed)
                else:
                    filtered_shop_ids = [sid for sid in filtered_shop_ids if sid in allowed]
            elif effective_scope == "SELF":
                if ctx.employee_id is None:
                    return []
                scoped_employee_id = ctx.employee_id

        return self.order_repo.sales_net_performance(
            start_date=start_date,
            end_date=end_date,
            shop_id=shop_id,
            shop_ids=filtered_shop_ids,
            employee_id=scoped_employee_id,
        )
