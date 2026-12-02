"""Purchase service: full CRUD, receiving, and cancellation over `purchase_order`."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO, DocPrefix, InventoryRefType, PurchaseStatus
from app.core.exceptions import BusinessError, NotFoundError
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.models.org import Employee, Warehouse
from app.models.partner import Supplier
from app.models.product import Product, ProductSku
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.schemas.inventory import BatchInboundSchema
from app.schemas.purchase import (
    PurchaseOrderCreateSchema,
    PurchaseOrderQuerySchema,
    PurchaseOrderUpdateSchema,
    PurchaseReceiveSchema,
)
from app.services.inventory_service import InventoryService
from app.utils.codegen import generate_doc_no


class PurchaseService:
    """Procurement order creation, querying, partial/full batch receipt, and cancellation."""

    def __init__(self) -> None:
        self.inventory_service = InventoryService()

    def _resolve_purchaser_name(
        self,
        *,
        company_id: int,
        employee_id: int | None,
        username: str = "",
    ) -> str:
        """Resolve purchaser display name from current logged-in user (employee name -> username)."""
        if employee_id is not None:
            emp_name = db.session.scalar(
                select(Employee.name).where(
                    Employee.id == employee_id,
                    Employee.company_id == company_id,
                )
            )
            if emp_name:
                return str(emp_name)
        return (username or "").strip()

    def _enrich_purchase_orders(
        self, *, company_id: int, rows: list[PurchaseOrder]
    ) -> list[dict[str, Any]]:
        if not rows:
            return []

        missing_emp_ids = {
            r.employee_id
            for r in rows
            if not (r.purchaser_name or "").strip() and r.employee_id is not None
        }
        emp_map: dict[int, str] = {}
        if missing_emp_ids:
            emp_rows = db.session.execute(
                select(Employee.id, Employee.name).where(
                    Employee.company_id == company_id,
                    Employee.id.in_(missing_emp_ids),
                )
            ).all()
            emp_map = {int(eid): str(name) for eid, name in emp_rows if name}

        supplier_ids = {r.supplier_id for r in rows if r.supplier_id}
        supplier_map: dict[int, str] = {}
        if supplier_ids:
            sup_rows = db.session.execute(
                select(Supplier.id, Supplier.supplier_name).where(
                    Supplier.id.in_(supplier_ids),
                )
            ).all()
            supplier_map = {int(sid): str(name) for sid, name in sup_rows if name}

        warehouse_ids = {r.warehouse_id for r in rows if r.warehouse_id}
        warehouse_map: dict[int, str] = {}
        if warehouse_ids:
            wh_rows = db.session.execute(
                select(Warehouse.id, Warehouse.warehouse_name).where(
                    Warehouse.company_id == company_id,
                    Warehouse.id.in_(warehouse_ids),
                )
            ).all()
            warehouse_map = {int(wid): str(name) for wid, name in wh_rows if name}

        result: list[dict[str, Any]] = []
        for r in rows:
            d = r.to_dict()
            if not (d.get("purchaser_name") or "").strip() and r.employee_id in emp_map:
                d["purchaser_name"] = emp_map[r.employee_id]
            d["supplier_name"] = supplier_map.get(r.supplier_id, "") if r.supplier_id else ""
            d["warehouse_name"] = warehouse_map.get(r.warehouse_id, "") if r.warehouse_id else ""
            result.append(d)
        return result

    def create_purchase_order(
        self,
        *,
        company_id: int,
        payload: PurchaseOrderCreateSchema,
        employee_id: int | None = None,
        username: str = "",
    ) -> dict[str, Any]:
        purchaser_name = self._resolve_purchaser_name(
            company_id=company_id,
            employee_id=employee_id,
            username=username,
        )
        po = PurchaseOrder(
            company_id=company_id,
            purchase_no=generate_doc_no(DocPrefix.PURCHASE.value),
            supplier_id=payload.supplier_id,
            warehouse_id=payload.warehouse_id,
            employee_id=employee_id,
            purchaser_name=purchaser_name,
            shipping_fee=payload.shipping_fee,
            status=PurchaseStatus.PENDING_INBOUND.value,
            expect_arrive_date=payload.expect_arrive_date,
            remark=payload.remark,
        )
        db.session.add(po)
        db.session.flush()

        total = Decimal("0.00")
        items: list[PurchaseOrderItem] = []
        for item_in in payload.items:
            total_price = (item_in.quantity * item_in.unit_price).quantize(Decimal("0.01"))
            total += total_price
            item = PurchaseOrderItem(
                company_id=company_id,
                purchase_id=po.id,
                sku_id=item_in.sku_id,
                quote_id=item_in.quote_id,
                quantity=item_in.quantity,
                unit_price=item_in.unit_price,
                total_price=total_price,
                inbound_qty=Decimal("0.0000"),
                remark=item_in.remark,
            )
            db.session.add(item)
            items.append(item)

        po.total_amount = total
        db.session.commit()

        res = self._enrich_purchase_orders(company_id=company_id, rows=[po])[0]
        res["items"] = [i.to_dict() for i in items]
        return res

    def list_purchase_orders(
        self,
        *,
        company_id: int,
        query: PurchaseOrderQuerySchema,
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(PurchaseOrder).where(
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.deleted_at == DELETED_AT_ZERO,
        )
        if query.supplier_id is not None:
            stmt = stmt.where(PurchaseOrder.supplier_id == query.supplier_id)
        if query.warehouse_id is not None:
            stmt = stmt.where(PurchaseOrder.warehouse_id == query.warehouse_id)
        if query.employee_id is not None:
            stmt = stmt.where(PurchaseOrder.employee_id == query.employee_id)
        if query.status is not None:
            stmt = stmt.where(PurchaseOrder.status == query.status)
        if query.keyword:
            like = f"%{query.keyword}%"
            stmt = stmt.where(
                PurchaseOrder.purchase_no.ilike(like)
                | PurchaseOrder.purchaser_name.ilike(like)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(PurchaseOrder.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_purchase_orders(company_id=company_id, rows=rows), total

    def get_purchase_detail(self, *, company_id: int, po_id: int) -> dict[str, Any]:
        po = db.session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id == po_id,
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        items = db.session.scalars(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.company_id == company_id,
                PurchaseOrderItem.purchase_id == po.id,
                PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        batches = db.session.scalars(
            select(InventoryBatch).where(
                InventoryBatch.company_id == company_id,
                InventoryBatch.purchase_order_id == po.id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        data = self._enrich_purchase_orders(company_id=company_id, rows=[po])[0]
        sku_ids = {i.sku_id for i in items if i.sku_id}
        sku_meta: dict[int, dict[str, str]] = {}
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
            for sid, sku_code, package_size, base_unit, product_name in sku_rows:
                sku_meta[int(sid)] = {
                    "sku_code": sku_code or "",
                    "package_size": package_size or "",
                    "base_unit": base_unit or "",
                    "product_name": product_name or "",
                }
        enriched_items = []
        for i in items:
            d = i.to_dict()
            meta = sku_meta.get(i.sku_id, {})
            d["sku_code"] = meta.get("sku_code", "")
            d["product_name"] = meta.get("product_name", "")
            d["package_size"] = meta.get("package_size", "")
            d["base_unit"] = meta.get("base_unit", "")
            enriched_items.append(d)
        data["items"] = enriched_items
        data["batches"] = [b.to_dict() for b in batches]
        return data

    def update_purchase_order(
        self,
        *,
        company_id: int,
        po_id: int,
        payload: PurchaseOrderUpdateSchema,
    ) -> dict[str, Any]:
        po = db.session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id == po_id,
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        if po.status in {PurchaseStatus.ALL_INBOUND.value, PurchaseStatus.CANCELLED.value}:
            raise BusinessError("已完成入库或已取消的采购单不允许编辑")
        for k, v in payload.model_dump(exclude_none=True).items():
            setattr(po, k, v)
        db.session.commit()
        return po.to_dict()

    def cancel_purchase_order(self, *, company_id: int, po_id: int) -> dict[str, Any]:
        po = db.session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id == po_id,
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        if po.status != PurchaseStatus.PENDING_INBOUND.value:
            raise BusinessError("仅待入库状态的采购单可直接取消")
        po.status = PurchaseStatus.CANCELLED.value
        db.session.commit()
        return po.to_dict()

    def delete_purchase_order(self, *, company_id: int, po_id: int) -> None:
        po = db.session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id == po_id,
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        if po.status in {PurchaseStatus.PARTIAL_INBOUND.value, PurchaseStatus.ALL_INBOUND.value}:
            raise BusinessError("已有入库记录的采购单不允许删除")
        po.soft_delete()
        po_items = db.session.scalars(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.company_id == company_id,
                PurchaseOrderItem.purchase_id == po.id,
                PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        for item in po_items:
            item.soft_delete()
        db.session.commit()

    def receive_purchase_order(
        self,
        *,
        company_id: int,
        po_id: int,
        payload: PurchaseReceiveSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        po = db.session.scalars(
            select(PurchaseOrder)
            .where(
                PurchaseOrder.id == po_id,
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
            .with_for_update()
        ).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        if po.status == PurchaseStatus.CANCELLED.value:
            raise BusinessError("已取消的采购单不能入库")

        po_items = {
            item.id: item
            for item in db.session.scalars(
                select(PurchaseOrderItem).where(
                    PurchaseOrderItem.purchase_id == po.id,
                    PurchaseOrderItem.company_id == company_id,
                    PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }

        created_batches: list[dict[str, Any]] = []
        try:
            for rec in payload.items:
                po_item = po_items.get(rec.purchase_item_id)
                if po_item is None:
                    raise NotFoundError(f"采购明细 {rec.purchase_item_id} 不存在")
                new_inbound = Decimal(po_item.inbound_qty or Decimal("0")) + rec.inbound_qty
                if new_inbound > Decimal(po_item.quantity):
                    raise BusinessError(f"SKU({po_item.sku_id}) 入库数量超出采购数量")
                po_item.inbound_qty = new_inbound

                batch_dict = self.inventory_service.inbound_batch(
                    company_id=company_id,
                    payload=BatchInboundSchema(
                        warehouse_id=po.warehouse_id,
                        sku_id=po_item.sku_id,
                        batch_no=rec.batch_no,
                        supplier_id=po.supplier_id,
                        qty=rec.inbound_qty,
                        purchase_price=Decimal(po_item.unit_price),
                        purchase_order_id=po.id,
                        purchase_item_id=po_item.id,
                        tracking_no=payload.tracking_no,
                        goods_name=rec.goods_name,
                        spec=rec.spec,
                        weight=rec.weight,
                        production_date=rec.production_date,
                        expire_date=rec.expire_date,
                        ref_type=InventoryRefType.PURCHASE.value,
                        ref_id=po.id,
                        remark=payload.remark,
                    ),
                    operator_id=operator_id,
                    commit=False,
                )
                created_batches.append(batch_dict)

            all_received = all(
                Decimal(i.inbound_qty or Decimal("0")) >= Decimal(i.quantity)
                for i in po_items.values()
            )
            po.status = (
                PurchaseStatus.ALL_INBOUND.value
                if all_received
                else PurchaseStatus.PARTIAL_INBOUND.value
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        return {
            "purchase_order": po.to_dict(),
            "received_batches": created_batches,
        }
