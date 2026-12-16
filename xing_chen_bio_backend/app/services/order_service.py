"""Order & fulfillment service: full CRUD, sales attribution, SELF/DROP_SHIP, returns, samples."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update

from app.core.constants import (
    DELETED_AT_ZERO,
    GLOBAL_COMPANY_ID,
    DeliveryStatus,
    DeliveryType,
    DocPrefix,
    InboundType,
    InventoryRefType,
    OrderChannel,
    OrderPayStatus,
    OrderStatus,
    OrderType,
    PaymentRecordStatus,
    PlatformType,
    RefundStatus,
    ReturnStatus,
    ReturnType,
    SampleStatus,
    SettlementType,
)
from app.core.context import RequestContext
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, ValidationError
from app.extensions import db
from app.models.finance import OrderPayment, Refund
from app.models.fulfillment import (
    DeliveryItem,
    DeliveryNote,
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
from app.services.inventory_service import InventoryService
from app.utils.codegen import next_doc_no, today_cn
from app.utils.date_util import calc_monthly_due_date, today_business


@dataclass
class ReturnBatchBalance:
    warehouse_id: int
    remaining_qty: Decimal = Decimal("0")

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

    def __init__(self) -> None:
        self.order_repo = OrderRepository()
        self.inventory_service = InventoryService()

    def _infer_sales_employee(
        self,
        *,
        company_id: int,
        shop_id: int,
        explicit_employee_id: int | None,
        operator_employee_id: int | None,
        ref_date: date | None = None,
    ) -> tuple[int | None, str]:
        check_date = ref_date or today_business()
        charge = db.session.scalars(
            select(EmployeeShopCharge)
            .where(
                EmployeeShopCharge.company_id == company_id,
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
        company_id: int,
        rows: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Batch-populate shop_name, customer_name, employee_name onto dict rows."""
        if not rows:
            return rows

        shop_ids = {r["shop_id"] for r in rows if r.get("shop_id") is not None}
        customer_ids = {r["customer_id"] for r in rows if r.get("customer_id") is not None}
        employee_ids = {r["employee_id"] for r in rows if r.get("employee_id") is not None}

        shop_map: dict[int, tuple[str, int | None]] = {}
        if shop_ids:
            shop_map = {
                int(sid): (str(name or ""), int(eid) if eid is not None else None)
                for sid, name, eid in db.session.execute(
                    select(Shop.id, Shop.shop_name, Shop.entity_id).where(
                        Shop.company_id == company_id, Shop.id.in_(shop_ids)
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
                        LegalEntity.company_id == company_id, LegalEntity.id.in_(entity_ids)
                    )
                ).all()
            }

        customer_map: dict[int, str] = {}
        if customer_ids:
            customer_map = {
                int(cid): str(name)
                for cid, name in db.session.execute(
                    select(Customer.id, Customer.customer_name).where(
                        Customer.company_id == company_id, Customer.id.in_(customer_ids)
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
                        Employee.company_id == company_id, Employee.id.in_(employee_ids)
                    )
                ).all()
                if name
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
        return rows

    @staticmethod
    def _fmt_qty(qty: Decimal | float | str) -> str:
        val = Decimal(str(qty))
        normalized = val.normalize()
        text = format(normalized, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    def _load_sku_meta(self, *, company_id: int, sku_ids: set[int]) -> dict[int, dict[str, Any]]:
        if not sku_ids:
            return {}
        rows = db.session.execute(
            select(
                ProductSku.id,
                ProductSku.sku_code,
                ProductSku.package_size,
                ProductSku.base_unit,
                Product.product_name,
            )
            .outerjoin(Product, Product.id == ProductSku.product_id)
            .where(
                ProductSku.id.in_(sku_ids),
                ProductSku.company_id.in_((company_id, 0)),
            )
        ).all()
        return {
            int(sid): {
                "sku_code": str(sku_code or ""),
                "package_size": str(package_size or ""),
                "base_unit": str(base_unit or ""),
                "product_name": str(product_name or ""),
            }
            for sid, sku_code, package_size, base_unit, product_name in rows
        }

    def _enrich_deliveries(
        self,
        *,
        company_id: int,
        deliveries: list[DeliveryNote],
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
                OrderInfo.company_id == company_id, OrderInfo.id.in_(order_ids)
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
                    Shop.company_id == company_id, Shop.id.in_(shop_ids)
                )
            ).all()
            if name
        }
        customer_map = (
            {
                int(cid): str(name)
                for cid, name in db.session.execute(
                    select(Customer.id, Customer.customer_name).where(
                        Customer.company_id == company_id, Customer.id.in_(customer_ids)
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
                        Warehouse.company_id == company_id, Warehouse.id.in_(warehouse_ids)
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
                        Supplier.company_id == company_id, Supplier.id.in_(supplier_ids)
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
                    DeliveryItem.company_id == company_id,
                    DeliveryItem.delivery_id.in_(delivery_ids),
                )
                .order_by(DeliveryItem.id.asc())
            ).all()
        )
        order_item_ids = {it.order_item_id for it in dn_items}
        order_item_info_map: dict[int, tuple[int, Decimal, str]] = (
            {
                int(oi_id): (int(sku_id), Decimal(qty or Decimal("0")), str(u or ""))
                for oi_id, sku_id, qty, u in db.session.execute(
                    select(OrderItem.id, OrderItem.sku_id, OrderItem.quantity, OrderItem.unit).where(
                        OrderItem.company_id == company_id,
                        OrderItem.id.in_(order_item_ids),
                    )
                ).all()
            }
            if order_item_ids
            else {}
        )
        all_sku_ids: set[int] = {info[0] for info in order_item_info_map.values()}
        for it in dn_items:
            if it.sku_id is not None:
                all_sku_ids.add(int(it.sku_id))
        sku_meta = self._load_sku_meta(company_id=company_id, sku_ids=all_sku_ids)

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
                    OrderItemBatch.company_id == company_id,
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
            item_dict["is_substituted"] = bool(
                actual_sku_id is not None and order_sku_id is not None and actual_sku_id != order_sku_id
            )
            item_dict["batches"] = batches
            item_dict["batch_nos"] = ", ".join(b["batch_no"] for b in batches if b["batch_no"])
            item_dict["drop_ship_cost_price"] = (
                batches[0]["cost_price"] if batches and batches[0]["batch_id"] is None else None
            )
            items_by_dn[it.delivery_id].append(item_dict)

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
            d["supplier_name"] = (
                supplier_map.get(dn.supplier_id, "") if dn.supplier_id is not None else ""
            )
            enriched_items = items_by_dn.get(dn.id, [])
            d["items"] = enriched_items
            d["item_count"] = len(enriched_items)
            summary_parts: list[str] = []
            for item_d in enriched_items:
                label = item_d["product_name"] or item_d["sku_code"] or f"SKU#{item_d['sku_id']}"
                spec = f"({item_d['package_size']})" if item_d["package_size"] else ""
                unit = item_d["unit"] or item_d["base_unit"] or ""
                summary_parts.append(f"{label}{spec} × {self._fmt_qty(item_d['quantity'])}{unit}")
            d["items_summary"] = "、".join(summary_parts)
            result.append(d)
        return result

    def _enrich_order_shipping_progress(
        self,
        *,
        company_id: int,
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
                    OrderItem.company_id == company_id,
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
                    DeliveryNote.company_id == company_id,
                    DeliveryNote.order_id.in_(order_ids),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryNote.order_id)
            ).all()
        }
        count_by_order: dict[int, int] = {
            int(oid): int(cnt or 0)
            for oid, cnt in db.session.execute(
                select(DeliveryNote.order_id, func.count(DeliveryNote.id))
                .where(
                    DeliveryNote.company_id == company_id,
                    DeliveryNote.order_id.in_(order_ids),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryNote.order_id)
            ).all()
        }

        for r in rows:
            oid = int(r["id"])
            delivery_count = count_by_order.get(oid, 0)
            ordered_qty = ordered_by_order.get(oid, Decimal("0"))
            shipped_qty = shipped_by_order.get(oid, Decimal("0"))
            r["delivery_count"] = delivery_count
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
        company_id: int,
        payload: OrderCreateSchema,
        operator_employee_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        shop = db.session.scalars(
            select(Shop).where(
                Shop.id == payload.shop_id,
                Shop.company_id == company_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if shop is None:
            raise NotFoundError("来源店铺不存在")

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
                    OrderInfo.company_id == company_id,
                    OrderInfo.order_no == platform_order_no,
                    OrderInfo.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if dup is not None:
                raise ConflictError(f"线上订单号「{platform_order_no}」已存在，请勿重复录单")
            resolved_order_no = platform_order_no
        else:
            resolved_order_no = next_doc_no(company_id=company_id, prefix=DocPrefix.ORDER.value)

        customer = db.session.scalars(
            select(Customer).where(
                Customer.id == payload.customer_id,
                Customer.company_id == company_id,
                Customer.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if customer is None:
            raise NotFoundError("客户不存在")

        if payload.employee_id is not None:
            target_emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == payload.employee_id,
                    Employee.company_id == company_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if target_emp is None:
                raise NotFoundError("目标销售员工不存在")
            if int(target_emp.status or 0) != 1:
                raise BusinessError("目标员工已离职，不能分派订单业绩")

        employee_id, attribution_source = self._infer_sales_employee(
            company_id=company_id,
            shop_id=payload.shop_id,
            explicit_employee_id=payload.employee_id,
            operator_employee_id=operator_employee_id,
        )

        is_brush = payload.order_type == OrderType.BRUSH or payload.is_exclude_stat == 1
        now = datetime.now().replace(microsecond=0)

        # 明细必须指向真实存在的 SKU（本租户私有或全局共享），否则会产生无法履约的孤儿订单
        requested_sku_ids = {int(item.sku_id) for item in payload.items}
        valid_sku_ids = {
            int(sid)
            for sid in db.session.scalars(
                select(ProductSku.id).where(
                    ProductSku.id.in_(requested_sku_ids),
                    ProductSku.company_id.in_((company_id, GLOBAL_COMPANY_ID)),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        missing = sorted(requested_sku_ids - valid_sku_ids)
        if missing:
            raise NotFoundError(f"商品 SKU 不存在或已删除: {', '.join(str(s) for s in missing)}")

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

        effective_paid = False if resolved_settlement == SettlementType.MONTHLY.value else bool(payload.paid)
        order_due_date = (
            calc_monthly_due_date(today_cn(), int(customer.monthly_due_day or 15))
            if resolved_settlement == SettlementType.MONTHLY.value
            else None
        )

        order = OrderInfo(
            company_id=company_id,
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
        )
        db.session.add(order)
        db.session.flush()

        total = Decimal("0.00")
        items: list[OrderItem] = []
        for item_in in payload.items:
            # Always freeze authoritative live cost snapshot on order creation (never linked dynamically)
            snap = resolve_sku_current_cost(company_id=company_id, sku_id=item_in.sku_id)
            if snap.cost_source != "NONE":
                cost_snapshot = snap.cost_price
                cost_source = snap.cost_source
            elif item_in.manual_cost_price is not None:
                cost_snapshot = item_in.manual_cost_price.quantize(Decimal("0.0001"))
                cost_source = "MANUAL"
            else:
                cost_snapshot = Decimal("0.0000")
                cost_source = "NONE"

            if item_in.unit_price is not None:
                unit_price = item_in.unit_price
            else:
                unit_price = (cost_snapshot + (item_in.markup_amount or Decimal("0"))).quantize(
                    Decimal("0.0001")
                )
                if unit_price < 0:
                    raise BusinessError("加价后的成交单价不能为负数")

            total_price = (item_in.quantity * unit_price).quantize(Decimal("0.01"))
            total += total_price
            item = OrderItem(
                company_id=company_id,
                order_id=order.id,
                sku_id=item_in.sku_id,
                quantity=item_in.quantity,
                unit=(item_in.unit or "").strip()[:20],
                unit_price=unit_price,
                cost_price_snapshot=cost_snapshot,
                cost_source=cost_source,
                total_price=total_price,
            )
            db.session.add(item)
            items.append(item)

        order.pay_amount = total

        # 月结风控强拦截：超授信额度或存在逾期未结款项时，普通业务员禁止下单，仅管理员或财务可放行
        if resolved_settlement == SettlementType.MONTHLY.value and not is_brush:
            from app.services.customer_service import CustomerService

            credit = CustomerService.compute_credit_summaries(
                company_id=company_id,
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
                    db.session.rollback()
                    raise BusinessError(
                        f"客户「{customer.customer_name}」存在 {credit['overdue_count']} 笔逾期未结款项"
                        f"（共 ¥{credit['overdue_amount']:.2f}），已拦截下单，请联系管理员或财务放行"
                    )
                limit = Decimal(credit["credit_limit"])
                projected = Decimal(credit["unpaid_amount"]) + total
                if limit > Decimal("0.00") and projected > limit:
                    db.session.rollback()
                    raise BusinessError(
                        f"本次下单后客户累计欠款将达 ¥{projected:.2f}，超出授信额度 ¥{limit:.2f}，"
                        "已拦截下单，请联系管理员或财务放行/调额"
                    )

        # 报单即收款时补一条收款流水，保证订单 pay_status 与客户对账单口径一致
        if effective_paid:
            db.session.add(
                OrderPayment(
                    company_id=company_id,
                    pay_no=next_doc_no(company_id=company_id, prefix=DocPrefix.PAYMENT.value),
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
            if not is_brush:
                customer.order_count = int(customer.order_count or 0) + 1
            existing_rel = db.session.scalars(
                select(CustomerShopRel).where(
                    CustomerShopRel.company_id == company_id,
                    CustomerShopRel.customer_id == customer.id,
                    CustomerShopRel.shop_id == payload.shop_id,
                )
            ).first()
            if existing_rel is None:
                db.session.add(
                    CustomerShopRel(
                        company_id=company_id,
                        customer_id=customer.id,
                        shop_id=payload.shop_id,
                    )
                )

        AuthService.record_audit(
            company_id=company_id,
            operator_id=operator_employee_id,
            module="order",
            action="create",
            biz_id=order.id,
            detail={
                "order_no": order.order_no,
                "order_channel": order.order_channel,
                "shop_id": order.shop_id,
                "customer_id": order.customer_id,
                "pay_amount": str(order.pay_amount),
                "item_count": len(items),
            },
        )
        db.session.commit()

        data = self._enrich_entity_names(company_id=company_id, rows=[order.to_dict()])[0]
        data["attribution_source"] = attribution_source
        data["items"] = [i.to_dict() for i in items]
        return data

    def list_orders(
        self,
        *,
        company_id: int,
        query: OrderQuerySchema,
        ctx: RequestContext,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = self.order_repo.base_query(company_id=company_id)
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
                Shop.company_id == company_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
            if query.entity_id is not None:
                shop_sq = shop_sq.where(Shop.entity_id == query.entity_id)
            if query.taxpayer_type is not None:
                ent_sq = select(LegalEntity.id).where(
                    LegalEntity.company_id == company_id,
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
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                OrderInfo.order_no.ilike(like)
                | OrderInfo.platform_order_no.ilike(like)
                | OrderInfo.consignee.ilike(like)
            )
        if query.start_date:
            stmt = stmt.where(OrderInfo.created_at >= datetime.combine(query.start_date, time.min))
        if query.end_date:
            stmt = stmt.where(OrderInfo.created_at <= datetime.combine(query.end_date, time.max))
        stmt = stmt.order_by(OrderInfo.id.desc())
        rows, total = self.order_repo.paginate(stmt, page=query.page, page_size=query.page_size)
        enriched = self._enrich_entity_names(company_id=company_id, rows=[r.to_dict() for r in rows])
        return self._enrich_order_shipping_progress(company_id=company_id, rows=enriched), total

    def _get_order_checked(
        self,
        *,
        company_id: int,
        order_id: int,
        ctx: RequestContext | None = None,
        for_update: bool = False,
    ) -> OrderInfo:
        conditions = (
            OrderInfo.id == order_id,
            OrderInfo.company_id == company_id,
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
        company_id: int,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(company_id=company_id, order_id=order_id, ctx=ctx)
        items = db.session.scalars(
            select(OrderItem).where(
                OrderItem.company_id == company_id,
                OrderItem.order_id == order.id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        item_ids = [i.id for i in items]
        batches = (
            db.session.scalars(
                select(OrderItemBatch).where(
                    OrderItemBatch.company_id == company_id,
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
                    DeliveryNote.company_id == company_id,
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
                        DeliveryItem.company_id == company_id,
                        DeliveryItem.order_item_id.in_(item_ids),
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .group_by(DeliveryItem.order_item_id)
                ).all()
            }
            if item_ids
            else {}
        )
        sku_ids_set = {int(i.sku_id) for i in items}
        sku_meta = self._load_sku_meta(
            company_id=company_id, sku_ids=sku_ids_set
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
                    InventoryBatch.company_id == company_id,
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
                OrderPayment.company_id == company_id,
                OrderPayment.order_id == order.id,
            )
        ).all()
        refunds = db.session.scalars(
            select(Refund).where(
                Refund.company_id == company_id,
                Refund.order_id == order.id,
            )
        ).all()
        brush_cost = db.session.scalars(
            select(BrushOrderCost).where(
                BrushOrderCost.company_id == company_id,
                BrushOrderCost.order_id == order.id,
            )
        ).first()

        data = self._enrich_entity_names(company_id=company_id, rows=[order.to_dict()])[0]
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
            shipped_qty = shipped_by_item.get(i.id, Decimal("0.0000"))
            remaining_qty = max(Decimal(i.quantity) - shipped_qty, Decimal("0.0000"))
            d["shipped_qty"] = shipped_qty
            d["remaining_qty"] = remaining_qty
            if shipped_qty > 0:
                any_item_shipped = True
            if remaining_qty > 0:
                all_items_shipped = False

            unit_markup = (Decimal(i.unit_price) - Decimal(i.cost_price_snapshot)).quantize(
                Decimal("0.0001")
            )
            line_cost = (Decimal(i.quantity) * Decimal(i.cost_price_snapshot)).quantize(
                Decimal("0.01")
            )
            snapshot_cost_total += line_cost
            d["unit_markup"] = unit_markup
            d["snapshot_line_profit"] = (Decimal(i.total_price) - line_cost).quantize(
                Decimal("0.01")
            )
            enriched_items.append(d)
        data["items"] = enriched_items
        data["snapshot_cost_total"] = snapshot_cost_total
        data["snapshot_profit_est"] = (Decimal(order.pay_amount) - snapshot_cost_total).quantize(
            Decimal("0.01")
        )
        data["batch_allocations"] = [b.to_dict() for b in batches]
        enriched_deliveries = self._enrich_deliveries(company_id=company_id, deliveries=deliveries)
        for idx, dn_dict in enumerate(enriched_deliveries, start=1):
            dn_dict["batch_seq"] = idx
        data["deliveries"] = enriched_deliveries
        data["delivery_count"] = len(enriched_deliveries)
        data["warehouse_stock_map"] = dict(warehouse_stock_map)
        if order.order_status in {OrderStatus.DELIVERED.value, OrderStatus.FINISHED.value} or all_items_shipped:
            data["ship_progress"] = "FULL"
        elif any_item_shipped or enriched_deliveries:
            data["ship_progress"] = "PARTIAL"
        else:
            data["ship_progress"] = "UNSHIPPED"
        data["payments"] = [p.to_dict() for p in payments]
        data["refunds"] = [r.to_dict() for r in refunds]
        data["brush_cost"] = brush_cost.to_dict() if brush_cost else None
        return data

    def update_order(
        self,
        *,
        company_id: int,
        order_id: int,
        payload: OrderUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(company_id=company_id, order_id=order_id, ctx=ctx)
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不允许编辑")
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
            company_id=company_id,
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="update",
            biz_id=order.id,
            detail={"order_no": order.order_no, "fields": list(updates.keys())},
        )
        db.session.commit()
        return order.to_dict()

    def assign_sales(
        self,
        *,
        company_id: int,
        order_id: int,
        employee_id: int,
        reason: str = "",
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(company_id=company_id, order_id=order_id, ctx=ctx)
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能改派销售")
        if order.order_status == OrderStatus.FINISHED.value:
            raise BusinessError("已完结的订单不能改派销售")
        target_emp = db.session.scalars(
            select(Employee).where(
                Employee.id == employee_id,
                Employee.company_id == company_id,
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
            company_id=company_id,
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

    def finish_order(
        self,
        *,
        company_id: int,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(company_id=company_id, order_id=order_id, ctx=ctx)
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消订单不能完结")
        if order.order_status == OrderStatus.FINISHED.value:
            return order.to_dict()
        if order.order_status not in {
            OrderStatus.DELIVERED.value,
            OrderStatus.PARTIAL_DELIVERED.value,
        }:
            raise BusinessError("未发货的订单不能直接完结，请先完成发货")
        order.order_status = OrderStatus.FINISHED.value
        order.finish_time = datetime.now().replace(microsecond=0)
        AuthService.record_audit(
            company_id=company_id,
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="finish",
            biz_id=order.id,
            detail={"order_no": order.order_no},
        )
        db.session.commit()
        return order.to_dict()

    def cancel_order(
        self,
        *,
        company_id: int,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            company_id=company_id, order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status in {
            OrderStatus.DELIVERED.value,
            OrderStatus.PARTIAL_DELIVERED.value,
            OrderStatus.FINISHED.value,
        }:
            raise BusinessError("已发货或已完结的订单请走退货退款/完结流程，不能直接取消")
        if order.order_status == OrderStatus.CANCELLED.value:
            return order.to_dict()
        existing_delivery = db.session.scalar(
            select(func.count(DeliveryNote.id)).where(
                DeliveryNote.company_id == company_id,
                DeliveryNote.order_id == order.id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        )
        if existing_delivery:
            raise BusinessError("该订单已有部分发货记录，请走退货退款流程，不能直接取消")

        order.order_status = OrderStatus.CANCELLED.value
        order.cancel_time = datetime.now().replace(microsecond=0)
        if order.customer_id is not None and order.is_exclude_stat == 0:
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == order.customer_id,
                    Customer.company_id == company_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if customer is not None and (customer.order_count or 0) > 0:
                customer.order_count = int(customer.order_count) - 1
        AuthService.record_audit(
            company_id=company_id,
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="cancel",
            biz_id=order.id,
            detail={"order_no": order.order_no},
        )
        db.session.commit()
        return order.to_dict()

    def delete_order(
        self,
        *,
        company_id: int,
        order_id: int,
        ctx: RequestContext | None = None,
    ) -> None:
        order = self._get_order_checked(
            company_id=company_id, order_id=order_id, ctx=ctx, for_update=True
        )
        if order.order_status not in {OrderStatus.PAID.value, OrderStatus.CANCELLED.value}:
            raise BusinessError("仅未发货或已取消订单支持软删除")
        existing_delivery = db.session.scalar(
            select(func.count(DeliveryNote.id)).where(
                DeliveryNote.company_id == company_id,
                DeliveryNote.order_id == order.id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        )
        if existing_delivery:
            raise BusinessError("该订单已有发货记录，不支持删除")
        if (
            order.order_status != OrderStatus.CANCELLED.value
            and order.customer_id is not None
            and order.is_exclude_stat == 0
        ):
            customer = db.session.scalars(
                select(Customer).where(
                    Customer.id == order.customer_id,
                    Customer.company_id == company_id,
                    Customer.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if customer is not None and (customer.order_count or 0) > 0:
                customer.order_count = int(customer.order_count) - 1

        order.soft_delete()
        order_items = db.session.scalars(
            select(OrderItem).where(
                OrderItem.company_id == company_id,
                OrderItem.order_id == order.id,
                OrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        for item in order_items:
            item.soft_delete()
        AuthService.record_audit(
            company_id=company_id,
            operator_id=ctx.employee_id if ctx else None,
            module="order",
            action="delete",
            biz_id=order.id,
            detail={"order_no": order.order_no},
        )
        db.session.commit()

    # --- Deliveries (`delivery_note`, `delivery_item`, `order_item_batch`) ---

    @staticmethod
    def _convert_unit_qty(qty: Decimal, from_unit: str | None, to_unit: str | None) -> Decimal:
        """Convert quantity between standard metric weight/volume units (g/kg/mg/t, ml/L).

        Returns `qty` unchanged if units match, either is empty, or units are non-convertible packaging.
        """
        f_u = (from_unit or "").strip().lower()
        t_u = (to_unit or "").strip().lower()
        if not f_u or not t_u or f_u == t_u:
            return qty
        weight_to_g = {"mg": Decimal("0.001"), "g": Decimal("1"), "kg": Decimal("1000"), "t": Decimal("1000000"), "吨": Decimal("1000000")}
        vol_to_ml = {"ml": Decimal("1"), "l": Decimal("1000")}
        if f_u in weight_to_g and t_u in weight_to_g:
            converted = (qty * weight_to_g[f_u] / weight_to_g[t_u]).quantize(Decimal("0.0001"))
            return converted if converted > 0 else Decimal("0.0001")
        if f_u in vol_to_ml and t_u in vol_to_ml:
            converted = (qty * vol_to_ml[f_u] / vol_to_ml[t_u]).quantize(Decimal("0.0001"))
            return converted if converted > 0 else Decimal("0.0001")
        return qty

    @staticmethod
    def _calc_delivery_fulfill_qty(
        *,
        req_qty: Decimal,
        req_unit: str,
        effective_sku_id: int,
        o_item: OrderItem,
        explicit_fulfill: Decimal | None,
        remaining: Decimal,
        label_prefix: str = "",
    ) -> Decimal:
        """Resolve how much of `o_item.quantity` a delivery line fulfills.

        - Standard same-SKU same-unit delivery enforces strict `req_qty <= remaining`.
        - When warehouse chooses a different SKU or unit (e.g. shipping 500g + 500g for a 1kg order),
          auto-converts g<->kg and ml<->L when possible, or allows flexible non-blocking fulfillment.
        """
        if explicit_fulfill is not None:
            if explicit_fulfill > remaining:
                raise BusinessError(f"{label_prefix}订单明细 {o_item.id} 折算抵扣量超过未发数量({remaining})")
            return explicit_fulfill

        o_unit = (o_item.unit or "").strip().lower()
        r_unit = (req_unit or "").strip().lower()
        same_sku = effective_sku_id == int(o_item.sku_id)
        same_unit = (not r_unit) or (not o_unit) or (r_unit == o_unit)

        if same_sku and same_unit:
            if req_qty > remaining:
                raise BusinessError(f"{label_prefix}订单明细 {o_item.id} 发货数量超过未发数量({remaining})")
            return req_qty

        # Auto-convert standard metric weight/volume pairs when units differ
        converted: Decimal | None = None
        if r_unit == "g" and o_unit == "kg":
            converted = (req_qty / Decimal("1000")).quantize(Decimal("0.0001"))
        elif r_unit == "kg" and o_unit == "g":
            converted = (req_qty * Decimal("1000")).quantize(Decimal("0.0001"))
        elif r_unit == "ml" and o_unit == "l":
            converted = (req_qty / Decimal("1000")).quantize(Decimal("0.0001"))
        elif r_unit == "l" and o_unit == "ml":
            converted = (req_qty * Decimal("1000")).quantize(Decimal("0.0001"))

        if converted is not None:
            return min(converted, remaining) if remaining > 0 else Decimal("0.0000")
        # Warehouse substituted product or non-convertible packaging unit: do not block shipment
        return Decimal("0.0000")

    def _validate_delivery_skus(self, *, company_id: int, sku_ids: set[int]) -> None:
        if not sku_ids:
            return
        found = set(
            db.session.scalars(
                select(ProductSku.id).where(
                    ProductSku.id.in_(sku_ids),
                    ProductSku.company_id.in_([0, company_id]),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        )
        missing = sku_ids - {int(x) for x in found}
        if missing:
            raise NotFoundError(f"实发商品 SKU 不存在: {sorted(missing)}")

    def ship_order(
        self,
        *,
        company_id: int,
        payload: DeliveryCreateSchema,
        operator_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            company_id=company_id, order_id=payload.order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消订单不能发货")

        order_items = list(
            db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.company_id == company_id,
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
                    DeliveryItem.company_id == company_id,
                    DeliveryItem.order_item_id.in_(list(item_map.keys())),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryItem.order_item_id)
            ).all()
        }

        # (order_item, actual_sku_id, ship_qty, ship_unit, fulfill_qty, drop_cost, remark)
        ship_plan: list[tuple[OrderItem, int, Decimal, str, Decimal, Decimal, str]] = []
        custom_sku_ids: set[int] = set()
        if payload.items:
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
                fulfill_qty = self._calc_delivery_fulfill_qty(
                    req_qty=req_it.quantity,
                    req_unit=req_unit,
                    effective_sku_id=effective_sku_id,
                    o_item=o_item,
                    explicit_fulfill=req_it.order_fulfill_qty,
                    remaining=remaining,
                )
                shipped_map[o_item.id] = shipped_qty + fulfill_qty
                ship_plan.append(
                    (
                        o_item,
                        effective_sku_id,
                        req_it.quantity,
                        req_unit,
                        fulfill_qty,
                        req_it.drop_ship_cost_price,
                        (req_it.remark or "").strip(),
                    )
                )
            self._validate_delivery_skus(company_id=company_id, sku_ids=custom_sku_ids)
        else:
            for o_item in order_items:
                remaining = Decimal(o_item.quantity) - shipped_map.get(o_item.id, Decimal("0"))
                if remaining > 0:
                    ship_plan.append(
                        (
                            o_item,
                            int(o_item.sku_id),
                            remaining,
                            (o_item.unit or "").strip()[:20],
                            remaining,
                            Decimal("0.0000"),
                            "",
                        )
                    )

        if not ship_plan:
            raise BusinessError("该订单已全部发货，无可发数量")

        now = datetime.now().replace(microsecond=0)
        is_drop_ship = payload.delivery_type == DeliveryType.DROP_SHIP
        effective_wh_id = 0 if is_drop_ship else payload.warehouse_id

        try:
            delivery = DeliveryNote(
                company_id=company_id,
                warehouse_id=effective_wh_id,
                shop_id=order.shop_id,
                delivery_no=next_doc_no(company_id=company_id, prefix=DocPrefix.DELIVERY.value),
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
                company_id=company_id,
                sku_ids={actual_sku_id for _, actual_sku_id, *_ in ship_plan},
            )

            for o_item, actual_sku_id, ship_qty, ship_unit, fulfill_qty, drop_cost, item_remark in ship_plan:
                sku_base_unit = ship_sku_meta.get(actual_sku_id, {}).get("base_unit", "")
                deduct_qty = self._convert_unit_qty(ship_qty, ship_unit, sku_base_unit)
                dn_item = DeliveryItem(
                    company_id=company_id,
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
                        company_id=company_id,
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
                    total_cost += (deduct_qty * drop_cost).quantize(Decimal("0.01"))
                else:
                    slices = self.inventory_service.deduct_fefo(
                        company_id=company_id,
                        warehouse_id=effective_wh_id,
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
                            company_id=company_id,
                            shop_id=order.shop_id,
                            warehouse_id=effective_wh_id,
                            order_item_id=o_item.id,
                            delivery_item_id=dn_item.id,
                            batch_id=sl.batch_id,
                            quantity=sl.qty,
                            cost_price=sl.cost_price,
                        )
                        db.session.add(alloc)
                        batch_allocs.append(alloc)
                        total_cost += (sl.qty * sl.cost_price).quantize(Decimal("0.01"))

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
                        DeliveryItem.company_id == company_id,
                        DeliveryItem.order_item_id.in_(list(item_map.keys())),
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .group_by(DeliveryItem.order_item_id)
                ).all()
            }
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
                company_id=company_id,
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
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        data = self._enrich_deliveries(company_id=company_id, deliveries=[delivery])[0]
        data["batch_allocations"] = [a.to_dict() for a in batch_allocs]
        data["shipment_cost_amount"] = total_cost
        data["order_status"] = order.order_status
        data["all_shipped"] = all_shipped
        data["ship_progress"] = "FULL" if all_shipped else "PARTIAL"
        return data

    def ship_order_batch(
        self,
        *,
        company_id: int,
        payload: DeliveryBatchCreateSchema,
        operator_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        """Atomically create multiple deliveries for one order (e.g., item A from warehouse + item B drop-ship)."""
        order = self._get_order_checked(
            company_id=company_id, order_id=payload.order_id, ctx=ctx, for_update=True
        )
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消订单不能发货")

        order_items = list(
            db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.company_id == company_id,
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
                    DeliveryItem.company_id == company_id,
                    DeliveryItem.order_item_id.in_(list(item_map.keys())),
                    DeliveryNote.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(DeliveryItem.order_item_id)
            ).all()
        }

        # Pre-validate cumulative quantities across all packages in this batch
        package_plans: list[
            tuple[Any, list[tuple[OrderItem, int, Decimal, str, Decimal, Decimal, str]]]
        ] = []
        custom_sku_ids: set[int] = set()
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
                fulfill_qty = self._calc_delivery_fulfill_qty(
                    req_qty=req_it.quantity,
                    req_unit=req_unit,
                    effective_sku_id=effective_sku_id,
                    o_item=o_item,
                    explicit_fulfill=req_it.order_fulfill_qty,
                    remaining=remaining,
                    label_prefix=f"包裹 {pkg_idx} ",
                )
                shipped_map[o_item.id] = shipped_qty + fulfill_qty
                pkg_items.append(
                    (
                        o_item,
                        effective_sku_id,
                        req_it.quantity,
                        req_unit,
                        fulfill_qty,
                        req_it.drop_ship_cost_price,
                        (req_it.remark or "").strip(),
                    )
                )
            package_plans.append((pkg, pkg_items))
        self._validate_delivery_skus(company_id=company_id, sku_ids=custom_sku_ids)

        now = datetime.now().replace(microsecond=0)
        created_deliveries: list[DeliveryNote] = []

        try:
            total_shipping_cost = Decimal("0.00")
            batch_sku_meta = self._load_sku_meta(
                company_id=company_id,
                sku_ids={
                    actual_sku_id
                    for _, pkg_items in package_plans
                    for _, actual_sku_id, *_ in pkg_items
                },
            )
            for pkg, pkg_items in package_plans:
                is_drop_ship = pkg.delivery_type == DeliveryType.DROP_SHIP
                effective_wh_id = 0 if is_drop_ship else pkg.warehouse_id

                delivery = DeliveryNote(
                    company_id=company_id,
                    warehouse_id=effective_wh_id,
                    shop_id=order.shop_id,
                    delivery_no=next_doc_no(company_id=company_id, prefix=DocPrefix.DELIVERY.value),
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
                    sku_base_unit = batch_sku_meta.get(actual_sku_id, {}).get("base_unit", "")
                    deduct_qty = self._convert_unit_qty(ship_qty, ship_unit, sku_base_unit)
                    dn_item = DeliveryItem(
                        company_id=company_id,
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
                                company_id=company_id,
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
                        slices = self.inventory_service.deduct_fefo(
                            company_id=company_id,
                            warehouse_id=effective_wh_id,
                            sku_id=actual_sku_id,
                            qty=deduct_qty,
                            ref_type=InventoryRefType.ORDER.value,
                            ref_id=order.id,
                            operator_id=operator_id,
                            remark=f"发货单 {delivery.delivery_no}",
                            commit=False,
                        )
                        for sl in slices:
                            db.session.add(
                                OrderItemBatch(
                                    company_id=company_id,
                                    shop_id=order.shop_id,
                                    warehouse_id=effective_wh_id,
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
                        DeliveryItem.company_id == company_id,
                        DeliveryItem.order_item_id.in_(list(item_map.keys())),
                        DeliveryNote.deleted_at == DELETED_AT_ZERO,
                    )
                    .group_by(DeliveryItem.order_item_id)
                ).all()
            }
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
                company_id=company_id,
                operator_id=operator_id if operator_id is not None else (ctx.employee_id if ctx else None),
                module="fulfillment",
                action="ship_batch",
                biz_id=order.id,
                detail={
                    "order_no": order.order_no,
                    "delivery_nos": [d.delivery_no for d in created_deliveries],
                    "delivery_count": len(created_deliveries),
                    "all_shipped": all_shipped,
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        enriched = self._enrich_deliveries(company_id=company_id, deliveries=created_deliveries)
        return {
            "order_id": order.id,
            "order_no": order.order_no,
            "order_status": order.order_status,
            "all_shipped": all_shipped,
            "ship_progress": "FULL" if all_shipped else "PARTIAL",
            "delivery_count": len(enriched),
            "deliveries": enriched,
        }

    def list_deliveries(
        self,
        *,
        company_id: int,
        query: DeliveryQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(DeliveryNote).where(
            DeliveryNote.company_id == company_id,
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
                        OrderInfo.company_id == company_id,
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
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                DeliveryNote.delivery_no.ilike(like) | DeliveryNote.tracking_no.ilike(like)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(DeliveryNote.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_deliveries(company_id=company_id, deliveries=rows), total

    def _assert_order_linked_scope(
        self,
        *,
        company_id: int,
        order_id: int,
        shop_id: int | None,
        ctx: RequestContext | None,
    ) -> None:
        if ctx is None:
            return
        order_emp_id = db.session.scalar(
            select(OrderInfo.employee_id).where(
                OrderInfo.id == order_id,
                OrderInfo.company_id == company_id,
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
        company_id: int,
        delivery_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        dn = db.session.scalars(
            select(DeliveryNote).where(
                DeliveryNote.id == delivery_id,
                DeliveryNote.company_id == company_id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dn is None:
            raise NotFoundError("发货单不存在")
        self._assert_order_linked_scope(
            company_id=company_id,
            order_id=dn.order_id,
            shop_id=dn.shop_id,
            ctx=ctx,
        )
        data = self._enrich_deliveries(company_id=company_id, deliveries=[dn])[0]
        item_ids = [it["id"] for it in data["items"]]
        allocs = (
            db.session.scalars(
                select(OrderItemBatch).where(
                    OrderItemBatch.company_id == company_id,
                    OrderItemBatch.delivery_item_id.in_(item_ids),
                )
            ).all()
            if item_ids
            else []
        )
        data["batch_allocations"] = [a.to_dict() for a in allocs]
        return data

    def sign_delivery(
        self,
        *,
        company_id: int,
        delivery_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        dn = db.session.scalars(
            select(DeliveryNote).where(
                DeliveryNote.id == delivery_id,
                DeliveryNote.company_id == company_id,
                DeliveryNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if dn is None:
            raise NotFoundError("发货单不存在")
        self._assert_order_linked_scope(
            company_id=company_id,
            order_id=dn.order_id,
            shop_id=dn.shop_id,
            ctx=ctx,
        )
        dn.status = DeliveryStatus.SIGNED.value
        dn.sign_time = datetime.now().replace(microsecond=0)
        db.session.commit()
        return dn.to_dict()

    # --- Sales Returns (`sales_return_note`, `sales_return_item`) ---

    def _load_return_balances(
        self, *, company_id: int, order_id: int, order_items: dict[int, OrderItem]
    ) -> tuple[dict[int, Decimal], dict[int, dict[int | None, ReturnBatchBalance]]]:
        """Subtract recorded returns from the original shipment quantities."""
        balances: dict[int, dict[int | None, ReturnBatchBalance]] = defaultdict(dict)
        allocation_rows = db.session.execute(
            select(
                OrderItemBatch.order_item_id,
                OrderItemBatch.batch_id,
                OrderItemBatch.quantity,
                OrderItemBatch.warehouse_id.label("shipped_warehouse_id"),
                InventoryBatch.warehouse_id,
                InventoryBatch.sku_id,
            )
            .outerjoin(
                InventoryBatch,
                (InventoryBatch.id == OrderItemBatch.batch_id)
                & (InventoryBatch.company_id == company_id)
                & (InventoryBatch.deleted_at == DELETED_AT_ZERO),
            )
            .where(
                OrderItemBatch.company_id == company_id,
                OrderItemBatch.order_item_id.in_(order_items),
            )
            .order_by(OrderItemBatch.id)
        )
        for row in allocation_rows:
            item_id, batch_id, quantity, shipped_warehouse_id, warehouse_id, sku_id = row
            if batch_id is None and shipped_warehouse_id == 0:
                warehouse_id = 0  # Supplier-fulfilled units have no local stock to restore.
            elif (
                warehouse_id is None
                or sku_id != order_items[item_id].sku_id
                or shipped_warehouse_id not in (0, warehouse_id)
            ):
                continue
            balance = balances[item_id].setdefault(batch_id, ReturnBatchBalance(warehouse_id))
            balance.remaining_qty += quantity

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
                SalesReturnItem.company_id == company_id,
                SalesReturnItem.order_item_id.in_(order_items),
                SalesReturnNote.company_id == company_id,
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
        unassigned: dict[int, Decimal] = defaultdict(Decimal)
        for item_id, batch_id, return_type, quantity in history:
            returned[item_id] += quantity
            if return_type in (None, ReturnType.RETURN_AND_REFUND):
                balance = balances[item_id].get(batch_id)
                matched = balance.take(quantity) if balance else Decimal("0")
                unassigned[item_id] += quantity - matched

        # Older returns could all be posted against the first batch. Reserve their
        # overflow against the remaining allocations without rewriting stock history.
        for item_id, remaining in unassigned.items():
            for balance in balances[item_id].values():
                if not remaining:
                    break
                remaining -= balance.take(remaining)
        return returned, balances

    def create_sales_return(
        self,
        *,
        company_id: int,
        payload: SalesReturnCreateSchema,
        operator_id: int | None = None,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        order = self._get_order_checked(
            company_id=company_id, order_id=payload.order_id, ctx=ctx, for_update=True
        )
        if order.customer_id is None:
            raise BusinessError("原订单未绑定客户，无法创建退货单")
        if order.order_status == OrderStatus.CANCELLED.value:
            raise BusinessError("已取消的订单不能创建退货单")

        order_items = {
            item.id: item
            for item in db.session.scalars(
                select(OrderItem).where(
                    OrderItem.order_id == order.id,
                    OrderItem.company_id == company_id,
                    OrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        returned_map, balances = self._load_return_balances(
            company_id=company_id, order_id=order.id, order_items=order_items
        )
        # 退货数量必须受"已发货且未退"约束：未发出的货无从退回，退款也不能超过已发部分
        returnable_remaining: dict[int, Decimal] = {
            item_id: sum(
                (bal.remaining_qty for bal in item_balances.values()), Decimal("0")
            )
            for item_id, item_balances in balances.items()
        }

        return_plan: dict[int, list[tuple[int | None, int, Decimal]]] = {}
        warehouses: set[int] = set()
        # Reserve explicitly identified batches before allocating unspecified quantities.
        for index, request in sorted(
            enumerate(payload.items), key=lambda entry: entry[1].batch_id is None
        ):
            item = order_items.get(request.order_item_id)
            if item is None:
                raise NotFoundError(f"原订单明细 {request.order_item_id} 不存在")
            already_returned = returned_map.get(item.id, Decimal("0"))
            cap_qty = returnable_remaining.get(item.id, Decimal("0"))
            if request.return_qty > cap_qty:
                raise BusinessError(
                    f"退货数量超出已发货未退数量（已退 {already_returned}，"
                    f"本次可退上限 {cap_qty}，订单数量 {item.quantity}）"
                )
            returned_map[item.id] = already_returned + request.return_qty
            returnable_remaining[item.id] = cap_qty - request.return_qty

            if request.return_type == ReturnType.REFUND_ONLY:
                return_plan[index] = [(request.batch_id, payload.warehouse_id, request.return_qty)]
                continue

            slices: list[tuple[int | None, int, Decimal]] = []
            remaining = request.return_qty
            for batch_id, balance in balances.get(item.id, {}).items():
                if request.batch_id is not None and batch_id != request.batch_id:
                    continue
                if payload.warehouse_id and balance.warehouse_id != payload.warehouse_id:
                    continue
                taken = balance.take(remaining)
                if taken:
                    slices.append((batch_id, balance.warehouse_id, taken))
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
                company_id=company_id,
                inbound_type=InboundType.TH,
                warehouse_id=note_warehouse_id,
                commit=False,
            )
            sr_note = SalesReturnNote(
                company_id=company_id,
                warehouse_id=note_warehouse_id,
                shop_id=order.shop_id,
                return_no=return_inbound_no,
                order_id=order.id,
                customer_id=order.customer_id,
                status=ReturnStatus.STORED.value,
                logistics_company=payload.logistics_company,
                tracking_no=payload.tracking_no,
                return_reason=payload.return_reason,
                remark=payload.remark,
            )
            db.session.add(sr_note)
            db.session.flush()

            sr_items: list[SalesReturnItem] = []
            for index, request in enumerate(payload.items):
                for batch_id, warehouse_id, quantity in return_plan[index]:
                    actual_qty = Decimal("0.0000")
                    if request.return_type == ReturnType.RETURN_AND_REFUND and batch_id is not None:
                        self.inventory_service.restock_from_return(
                            company_id=company_id,
                            batch_id=batch_id,
                            qty=quantity,
                            quality_status=request.quality_status,
                            return_id=sr_note.id,
                            inbound_no=return_inbound_no,
                            operator_id=operator_id,
                            commit=False,
                        )
                        actual_qty = quantity
                    item = SalesReturnItem(
                        company_id=company_id,
                        warehouse_id=warehouse_id,
                        return_id=sr_note.id,
                        order_item_id=request.order_item_id,
                        batch_id=batch_id,
                        return_qty=quantity,
                        actual_qty=actual_qty,
                        return_type=int(request.return_type),
                        quality_status=int(request.quality_status),
                    )
                    db.session.add(item)
                    sr_items.append(item)

            AuthService.record_audit(
                company_id=company_id,
                operator_id=operator_id if operator_id is not None else (ctx.employee_id if ctx else None),
                module="fulfillment",
                action="sales_return",
                biz_id=sr_note.id,
                detail={
                    "return_no": sr_note.return_no,
                    "order_id": order.id,
                    "order_no": order.order_no,
                    "item_count": len(sr_items),
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        data = sr_note.to_dict()
        data["items"] = [i.to_dict() for i in sr_items]
        return data

    def list_returns(
        self,
        *,
        company_id: int,
        query: SalesReturnQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(SalesReturnNote).where(
            SalesReturnNote.company_id == company_id,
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
                        OrderInfo.company_id == company_id,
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
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                SalesReturnNote.return_no.ilike(like) | SalesReturnNote.tracking_no.ilike(like)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(SalesReturnNote.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return self._enrich_entity_names(company_id=company_id, rows=[r.to_dict() for r in rows]), total

    def get_return_detail(
        self,
        *,
        company_id: int,
        return_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        note = db.session.scalars(
            select(SalesReturnNote).where(
                SalesReturnNote.id == return_id,
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if note is None:
            raise NotFoundError("退货单不存在")
        self._assert_order_linked_scope(
            company_id=company_id,
            order_id=note.order_id,
            shop_id=note.shop_id,
            ctx=ctx,
        )
        items = db.session.scalars(
            select(SalesReturnItem).where(
                SalesReturnItem.company_id == company_id,
                SalesReturnItem.return_id == note.id,
            )
        ).all()
        data = note.to_dict()
        data["items"] = [i.to_dict() for i in items]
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

    def update_return_status(
        self,
        *,
        company_id: int,
        return_id: int,
        payload: SalesReturnStatusUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        note = db.session.scalars(
            select(SalesReturnNote).where(
                SalesReturnNote.id == return_id,
                SalesReturnNote.company_id == company_id,
                SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if note is None:
            raise NotFoundError("退货单不存在")
        self._assert_order_linked_scope(
            company_id=company_id,
            order_id=note.order_id,
            shop_id=note.shop_id,
            ctx=ctx,
        )
        target_status = payload.status.value
        if target_status != note.status:
            allowed = self._RETURN_TRANSITIONS.get(note.status, set())
            if target_status not in allowed:
                raise BusinessError(f"退货单当前状态({note.status})不允许直接变更为 {target_status}")
            if target_status == ReturnStatus.REFUNDED.value:
                has_refund = db.session.scalar(
                    select(func.count(Refund.id)).where(
                        Refund.company_id == company_id,
                        Refund.return_id == note.id,
                        Refund.status == RefundStatus.SUCCESS.value,
                    )
                )
                if not has_refund:
                    raise BusinessError("退货单尚无关联的成功退款记录，请先在财务模块登记退款")
        note.status = target_status
        if payload.remark is not None:
            note.remark = payload.remark
        AuthService.record_audit(
            company_id=company_id,
            operator_id=ctx.employee_id if ctx else None,
            module="fulfillment",
            action="update_return_status",
            biz_id=note.id,
            detail={"return_no": note.return_no, "status": note.status},
        )
        db.session.commit()
        return note.to_dict()

    # --- Sample Orders (`sample_order`, `sample_item`) ---

    def _enrich_sample_orders(
        self,
        *,
        company_id: int,
        samples: list[SampleOrder],
    ) -> list[dict[str, Any]]:
        """Attach shop/customer/employee names and full SKU-enriched sample items."""
        if not samples:
            return []

        rows = self._enrich_entity_names(
            company_id=company_id,
            rows=[s.to_dict() for s in samples],
        )
        sample_ids = [s.id for s in samples]
        sample_items = list(
            db.session.scalars(
                select(SampleItem)
                .where(
                    SampleItem.company_id == company_id,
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

        for row in rows:
            order_items = items_by_order.get(row["id"], [])
            row["items"] = order_items
            row["item_count"] = len(order_items)
        return rows

    def create_sample_order(
        self,
        *,
        company_id: int,
        payload: SampleOrderCreateSchema,
        operator_employee_id: int | None = None,
    ) -> dict[str, Any]:
        items_fee_sum = sum(
            (Decimal(it.sample_fee or Decimal("0.00")) for it in payload.items),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"))
        if items_fee_sum > Decimal("0.00") or payload.sample_fee is None:
            total_sample_fee = items_fee_sum
        else:
            total_sample_fee = Decimal(payload.sample_fee).quantize(Decimal("0.01"))

        sample = SampleOrder(
            company_id=company_id,
            warehouse_id=payload.warehouse_id,
            shop_id=payload.shop_id,
            sample_no=next_doc_no(company_id=company_id, prefix=DocPrefix.SAMPLE.value),
            customer_id=payload.customer_id,
            employee_id=payload.employee_id or operator_employee_id,
            consignee=payload.consignee,
            consignee_phone=payload.consignee_phone,
            consignee_address=payload.consignee_address,
            status=SampleStatus.SHIPPED.value if payload.tracking_no else SampleStatus.INIT.value,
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
                company_id=company_id,
                shop_id=payload.shop_id,
                sample_order_id=sample.id,
                sku_id=it.sku_id,
                batch_id=it.batch_id,
                quantity=it.quantity,
                unit=(it.unit or "").strip()[:20],
                sample_fee=Decimal(it.sample_fee or Decimal("0.00")).quantize(Decimal("0.01")),
            )
            db.session.add(s_item)

        try:
            # 寄出即出库；仅在填写运单号（直接 SHIPPED）时立即扣减
            if sample.status == SampleStatus.SHIPPED.value:
                self._deduct_sample_stock(
                    company_id=company_id,
                    sample=sample,
                    payload=payload,
                    operator_id=operator_employee_id,
                )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return self._enrich_sample_orders(company_id=company_id, samples=[sample])[0]

    def _deduct_sample_stock(
        self,
        *,
        company_id: int,
        sample: SampleOrder,
        payload: SampleOrderCreateSchema,
        operator_id: int | None,
    ) -> None:
        """Deduct sample goods from stock so 打样单与实物库存保持一致。"""
        if sample.warehouse_id <= 0:
            raise BusinessError("打样单寄出必须选择出库仓库，否则无法扣减库存")
        smp_sku_meta = self._load_sku_meta(
            company_id=company_id, sku_ids={int(it.sku_id) for it in payload.items}
        )
        for it in payload.items:
            base_u = smp_sku_meta.get(int(it.sku_id), {}).get("base_unit", "")
            deduct_qty = self._convert_unit_qty(Decimal(it.quantity), it.unit, base_u)
            self.inventory_service.deduct_fefo(
                company_id=company_id,
                warehouse_id=sample.warehouse_id,
                sku_id=it.sku_id,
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
        company_id: int,
        query: SampleQuerySchema,
        ctx: RequestContext | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(SampleOrder).where(
            SampleOrder.company_id == company_id,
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
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                SampleOrder.sample_no.ilike(like) | SampleOrder.tracking_no.ilike(like)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(SampleOrder.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_sample_orders(company_id=company_id, samples=rows), total

    def get_sample_detail(
        self,
        *,
        company_id: int,
        sample_id: int,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        sample = db.session.scalars(
            select(SampleOrder).where(
                SampleOrder.id == sample_id,
                SampleOrder.company_id == company_id,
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
        return self._enrich_sample_orders(company_id=company_id, samples=[sample])[0]

    def update_sample_status(
        self,
        *,
        company_id: int,
        sample_id: int,
        payload: SampleStatusUpdateSchema,
        ctx: RequestContext | None = None,
    ) -> dict[str, Any]:
        sample = db.session.scalars(
            select(SampleOrder).where(
                SampleOrder.id == sample_id,
                SampleOrder.company_id == company_id,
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
        target_status = payload.status.value
        prev_status = sample.status
        if target_status != sample.status:
            allowed = self._SAMPLE_TRANSITIONS.get(sample.status, set())
            if target_status not in allowed:
                raise BusinessError(f"打样单当前状态({sample.status})不允许直接变更为 {target_status}")
        try:
            # 打样寄出即出库，取消则把已扣库存退回原批次
            if target_status == SampleStatus.SHIPPED.value and prev_status != SampleStatus.SHIPPED.value:
                items = db.session.scalars(
                    select(SampleItem).where(
                        SampleItem.company_id == company_id,
                        SampleItem.sample_order_id == sample.id,
                    )
                ).all()
                if sample.warehouse_id <= 0:
                    raise BusinessError("打样单寄出必须选择出库仓库，否则无法扣减库存")
                smp_sku_meta = self._load_sku_meta(
                    company_id=company_id, sku_ids={int(it.sku_id) for it in items}
                )
                for it in items:
                    base_u = smp_sku_meta.get(int(it.sku_id), {}).get("base_unit", "")
                    deduct_qty = self._convert_unit_qty(Decimal(it.quantity), it.unit, base_u)
                    self.inventory_service.deduct_fefo(
                        company_id=company_id,
                        warehouse_id=sample.warehouse_id,
                        sku_id=it.sku_id,
                        qty=deduct_qty,
                        ref_type=InventoryRefType.SAMPLE.value,
                        ref_id=sample.id,
                        operator_id=ctx.employee_id if ctx else None,
                        remark=f"打样单 {sample.sample_no}",
                        commit=False,
                    )
            elif target_status == SampleStatus.CANCELLED.value and prev_status == SampleStatus.SHIPPED.value:
                self.inventory_service.reverse_sample_outbound(
                    company_id=company_id,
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
                company_id=company_id,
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
        company_id: int,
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
                Shop.company_id == company_id,
                Shop.deleted_at == DELETED_AT_ZERO,
            )
            if entity_id is not None:
                shop_stmt = shop_stmt.where(Shop.entity_id == entity_id)
            if taxpayer_type:
                ent_sq = select(LegalEntity.id).where(
                    LegalEntity.company_id == company_id,
                    LegalEntity.taxpayer_type == taxpayer_type,
                    LegalEntity.deleted_at == DELETED_AT_ZERO,
                )
                shop_stmt = shop_stmt.where(Shop.entity_id.in_(ent_sq))
            filtered_shop_ids = [int(sid) for sid in db.session.scalars(shop_stmt).all()]

        scoped_employee_id: int | None = None
        if ctx is not None and not ctx.is_super_admin and ctx.data_scope != "COMPANY":
            if ctx.data_scope == "SHOP":
                allowed = set(ctx.shop_ids)
                if filtered_shop_ids is None:
                    filtered_shop_ids = list(allowed)
                else:
                    filtered_shop_ids = [sid for sid in filtered_shop_ids if sid in allowed]
            elif ctx.data_scope == "SELF":
                if ctx.employee_id is None:
                    return []
                scoped_employee_id = ctx.employee_id

        return self.order_repo.sales_net_performance(
            company_id=company_id,
            start_date=start_date,
            end_date=end_date,
            shop_id=shop_id,
            shop_ids=filtered_shop_ids,
            employee_id=scoped_employee_id,
        )
