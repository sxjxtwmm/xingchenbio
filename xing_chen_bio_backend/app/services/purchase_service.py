"""Purchase service: full CRUD, receiving, and cancellation over `purchase_order`."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import func, select, update

from app.core.constants import (
    DELETED_AT_ZERO,
    GLOBAL_COMPANY_ID,
    DocPrefix,
    InboundType,
    InventoryRefType,
    PurchaseStatus,
)
from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.models.org import Employee, Warehouse
from app.models.partner import Supplier, SupplierQuote
from app.models.product import Product, ProductSku
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.schemas.inventory import BatchInboundSchema
from app.schemas.purchase import (
    PurchaseOrderCreateSchema,
    PurchaseOrderQuerySchema,
    PurchaseOrderUpdateSchema,
    PurchaseReceiveSchema,
)
from app.services.auth_service import AuthService
from app.services.inventory_service import InventoryService
from app.utils.codegen import next_doc_no
from app.utils.date_util import today_business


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

        po_ids = [r.id for r in rows]
        item_progress: dict[int, tuple[int, int]] = {}
        if po_ids:
            for pid, qty, in_qty in db.session.execute(
                select(
                    PurchaseOrderItem.purchase_id,
                    PurchaseOrderItem.quantity,
                    PurchaseOrderItem.inbound_qty,
                ).where(
                    PurchaseOrderItem.company_id == company_id,
                    PurchaseOrderItem.purchase_id.in_(po_ids),
                    PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all():
                tot_cnt, rec_cnt = item_progress.get(int(pid), (0, 0))
                tot_cnt += 1
                if Decimal(in_qty or 0) >= Decimal(qty or 0) and Decimal(qty or 0) > 0:
                    rec_cnt += 1
                item_progress[int(pid)] = (tot_cnt, rec_cnt)

        today = today_business()
        result: list[dict[str, Any]] = []
        for r in rows:
            d = r.to_dict()
            if not (d.get("purchaser_name") or "").strip() and r.employee_id in emp_map:
                d["purchaser_name"] = emp_map[r.employee_id]
            d["supplier_name"] = supplier_map.get(r.supplier_id, "") if r.supplier_id else ""
            d["warehouse_name"] = warehouse_map.get(r.warehouse_id, "") if r.warehouse_id else ""
            tot_cnt, rec_cnt = item_progress.get(int(r.id), (0, 0))
            d["item_count"] = tot_cnt
            d["received_item_count"] = rec_cnt
            is_open = r.status in {
                PurchaseStatus.PENDING_INBOUND.value,
                PurchaseStatus.PARTIAL_INBOUND.value,
            }
            is_overdue = bool(is_open and r.expect_arrive_date and r.expect_arrive_date < today)
            d["is_overdue"] = is_overdue
            d["overdue_days"] = (today - r.expect_arrive_date).days if is_overdue and r.expect_arrive_date else 0
            result.append(d)
        return result

    def _assert_purchase_targets(self, *, company_id: int, payload) -> None:
        """Reject purchase orders pointing at suppliers / warehouses / SKUs outside the tenant."""
        supplier = db.session.scalars(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.company_id.in_((company_id, GLOBAL_COMPANY_ID)),
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if supplier is None:
            raise NotFoundError(f"供应商 #{payload.supplier_id} 不存在或已删除")

        if payload.warehouse_id and payload.warehouse_id > 0:
            warehouse = db.session.scalars(
                select(Warehouse).where(
                    Warehouse.id == payload.warehouse_id,
                    Warehouse.company_id == company_id,
                    Warehouse.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if warehouse is None:
                raise NotFoundError(f"收货仓库 #{payload.warehouse_id} 不存在或已删除")

        sku_ids = {int(i.sku_id) for i in payload.items}
        valid = {
            int(sid)
            for sid in db.session.scalars(
                select(ProductSku.id).where(
                    ProductSku.id.in_(sku_ids),
                    ProductSku.company_id.in_((company_id, GLOBAL_COMPANY_ID)),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        missing = sorted(sku_ids - valid)
        if missing:
            raise NotFoundError(f"采购 SKU 不存在或已删除: {', '.join(str(s) for s in missing)}")

        quote_ids = {int(i.quote_id) for i in payload.items if i.quote_id is not None}
        if quote_ids:
            quote_map = {
                int(q.id): q
                for q in db.session.scalars(
                    select(SupplierQuote).where(
                        SupplierQuote.id.in_(quote_ids),
                        SupplierQuote.company_id == company_id,
                        SupplierQuote.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            }
            for item_in in payload.items:
                if item_in.quote_id is None:
                    continue
                q = quote_map.get(int(item_in.quote_id))
                if q is None:
                    raise NotFoundError(f"关联供应商报价 #{item_in.quote_id} 不存在或已删除")
                if int(q.supplier_id) != int(payload.supplier_id) or int(q.sku_id) != int(item_in.sku_id):
                    raise BusinessError(
                        f"报价单 #{item_in.quote_id} 与当前供应商或原料 SKU 不匹配"
                    )

    def _get_po_locked(self, *, company_id: int, po_id: int) -> PurchaseOrder:
        conditions = (
            PurchaseOrder.id == po_id,
            PurchaseOrder.company_id == company_id,
            PurchaseOrder.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(PurchaseOrder).where(*conditions)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(PurchaseOrder)
                .where(*conditions)
                .values(updated_at=PurchaseOrder.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        po = db.session.scalars(stmt).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        return po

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
        self._assert_purchase_targets(company_id=company_id, payload=payload)
        try:
            po = PurchaseOrder(
                company_id=company_id,
                purchase_no=next_doc_no(company_id=company_id, prefix=DocPrefix.PURCHASE.value),
                supplier_id=payload.supplier_id,
                warehouse_id=payload.warehouse_id,
                employee_id=employee_id,
                purchaser_name=purchaser_name,
                shipping_fee=Decimal(payload.shipping_fee).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                ),
                status=PurchaseStatus.PENDING_INBOUND.value,
                expect_arrive_date=payload.expect_arrive_date,
                remark=payload.remark,
            )
            db.session.add(po)
            db.session.flush()

            total = Decimal("0.00")
            items: list[PurchaseOrderItem] = []
            for item_in in payload.items:
                qty_dec = Decimal(item_in.quantity)
                if item_in.total_price is not None:
                    total_price = Decimal(item_in.total_price).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    unit_price = (total_price / qty_dec).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                else:
                    unit_price = Decimal(item_in.unit_price or Decimal("0")).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    total_price = (qty_dec * unit_price).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                total += total_price
                item = PurchaseOrderItem(
                    company_id=company_id,
                    purchase_id=po.id,
                    sku_id=item_in.sku_id,
                    quote_id=item_in.quote_id,
                    quantity=qty_dec,
                    unit_price=unit_price,
                    total_price=total_price,
                    inbound_qty=Decimal("0.0000"),
                    remark=item_in.remark,
                )
                db.session.add(item)
                items.append(item)

            po.total_amount = total
            AuthService.record_audit(
                company_id=company_id,
                operator_id=employee_id,
                module="purchase",
                action="create",
                biz_id=po.id,
                detail={
                    "purchase_no": po.purchase_no,
                    "supplier_id": po.supplier_id,
                    "warehouse_id": po.warehouse_id,
                    "total_amount": str(po.total_amount),
                    "shipping_fee": str(po.shipping_fee or Decimal("0.00")),
                    "item_count": len(items),
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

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
        if query.start_date is not None:
            stmt = stmt.where(
                PurchaseOrder.created_at >= datetime.combine(query.start_date, time.min)
            )
        if query.end_date is not None:
            stmt = stmt.where(
                PurchaseOrder.created_at <= datetime.combine(query.end_date, time.max)
            )
        if query.overdue_only:
            stmt = stmt.where(
                PurchaseOrder.status.in_(
                    (PurchaseStatus.PENDING_INBOUND.value, PurchaseStatus.PARTIAL_INBOUND.value)
                ),
                PurchaseOrder.expect_arrive_date.is_not(None),
                PurchaseOrder.expect_arrive_date < today_business(),
            )
        if query.keyword:
            like = f"%{query.keyword}%"
            sup_match_ids = select(Supplier.id).where(
                Supplier.company_id.in_((company_id, GLOBAL_COMPANY_ID)),
                Supplier.deleted_at == DELETED_AT_ZERO,
                (Supplier.supplier_name.ilike(like) | Supplier.supplier_code.ilike(like)),
            )
            sku_match_po_ids = (
                select(PurchaseOrderItem.purchase_id)
                .join(ProductSku, ProductSku.id == PurchaseOrderItem.sku_id)
                .join(Product, Product.id == ProductSku.product_id)
                .where(
                    PurchaseOrderItem.company_id == company_id,
                    PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                    (
                        ProductSku.sku_code.ilike(like)
                        | Product.product_name.ilike(like)
                        | ProductSku.cas_no.ilike(like)
                    ),
                )
            )
            stmt = stmt.where(
                PurchaseOrder.purchase_no.ilike(like)
                | PurchaseOrder.purchaser_name.ilike(like)
                | PurchaseOrder.remark.ilike(like)
                | PurchaseOrder.supplier_id.in_(sup_match_ids)
                | PurchaseOrder.id.in_(sku_match_po_ids)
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
        quote_ids = {i.quote_id for i in items if i.quote_id}
        quote_no_map: dict[int, str] = {}
        if quote_ids:
            quote_rows = db.session.execute(
                select(SupplierQuote.id, SupplierQuote.quote_no).where(
                    SupplierQuote.id.in_(quote_ids)
                )
            ).all()
            quote_no_map = {int(qid): str(qno or "") for qid, qno in quote_rows}
        enriched_items = []
        for i in items:
            d = i.to_dict()
            meta = sku_meta.get(i.sku_id, {})
            d["sku_code"] = meta.get("sku_code", "")
            d["product_name"] = meta.get("product_name", "")
            d["package_size"] = meta.get("package_size", "")
            d["base_unit"] = meta.get("base_unit", "")
            d["quote_no"] = quote_no_map.get(i.quote_id, "") if i.quote_id else ""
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
        po = self._get_po_locked(company_id=company_id, po_id=po_id)
        if po.status in {PurchaseStatus.ALL_INBOUND.value, PurchaseStatus.CANCELLED.value}:
            raise BusinessError("已完成入库或已取消的采购单不允许编辑")
        if payload.warehouse_id is not None and payload.warehouse_id != po.warehouse_id:
            if po.status == PurchaseStatus.PARTIAL_INBOUND.value:
                raise BusinessError("已有入库记录的采购单不允许修改收货仓库")
            if payload.warehouse_id > 0:
                warehouse = db.session.scalars(
                    select(Warehouse).where(
                        Warehouse.id == payload.warehouse_id,
                        Warehouse.company_id == company_id,
                        Warehouse.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if warehouse is None:
                    raise NotFoundError(f"收货仓库 #{payload.warehouse_id} 不存在或已删除")
        if payload.shipping_fee is not None and po.status == PurchaseStatus.PARTIAL_INBOUND.value:
            raise BusinessError("已部分入库的采购单不允许修改运费，以免批次分摊成本失真")
        updates = payload.model_dump(exclude_none=True)
        for k, v in updates.items():
            setattr(po, k, v)
        AuthService.record_audit(
            company_id=company_id,
            module="purchase",
            action="update",
            biz_id=po.id,
            detail={"purchase_no": po.purchase_no, "fields": list(updates.keys())},
        )
        db.session.commit()
        return po.to_dict()

    def cancel_purchase_order(self, *, company_id: int, po_id: int) -> dict[str, Any]:
        po = self._get_po_locked(company_id=company_id, po_id=po_id)
        if po.status != PurchaseStatus.PENDING_INBOUND.value:
            raise BusinessError("仅待入库状态的采购单可直接取消")
        po.status = PurchaseStatus.CANCELLED.value
        AuthService.record_audit(
            company_id=company_id,
            module="purchase",
            action="cancel",
            biz_id=po.id,
            detail={"purchase_no": po.purchase_no},
        )
        db.session.commit()
        return po.to_dict()

    def delete_purchase_order(self, *, company_id: int, po_id: int) -> None:
        po = self._get_po_locked(company_id=company_id, po_id=po_id)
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
        AuthService.record_audit(
            company_id=company_id,
            module="purchase",
            action="delete",
            biz_id=po.id,
            detail={"purchase_no": po.purchase_no},
        )
        db.session.commit()

    def receive_purchase_order(
        self,
        *,
        company_id: int,
        po_id: int,
        payload: PurchaseReceiveSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        po = self._get_po_locked(company_id=company_id, po_id=po_id)
        if po.status == PurchaseStatus.CANCELLED.value:
            raise BusinessError("已取消的采购单不能入库")
        if po.status == PurchaseStatus.ALL_INBOUND.value:
            raise BusinessError("该采购单已全部入库，不能重复入库")

        idem_key = (payload.idempotency_key or "").strip()
        if idem_key:
            from app.models.auth import AuditLog

            dup_log = db.session.scalar(
                select(AuditLog.id).where(
                    AuditLog.company_id == company_id,
                    AuditLog.module == "purchase",
                    AuditLog.action == "receive",
                    AuditLog.biz_id == str(po.id),
                    AuditLog.detail_json.contains(f'"idempotency_key": "{idem_key}"'),
                )
            )
            if dup_log is not None:
                raise ConflictError(f"采购入库幂等键「{idem_key}」已处理，已拦截防重复入库")

        item_stmt = select(PurchaseOrderItem).where(
            PurchaseOrderItem.purchase_id == po.id,
            PurchaseOrderItem.company_id == company_id,
            PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
        )
        if db.engine.dialect.name != "sqlite":
            item_stmt = item_stmt.with_for_update()
        po_items = {item.id: item for item in db.session.scalars(item_stmt).all()}

        created_batches: list[dict[str, Any]] = []
        inbound_no = ""
        # 采购运费按货款金额比例摊入批次成本；若为 0 元赠品采购单，按数量比例分摊确保运费不丢失
        goods_total = sum(
            (Decimal(i.quantity or 0) * Decimal(i.unit_price or 0) for i in po_items.values()),
            Decimal("0.00"),
        )
        qty_total = sum(
            (Decimal(i.quantity or 0) for i in po_items.values()),
            Decimal("0.0000"),
        )
        freight_total = Decimal(po.shipping_fee or Decimal("0.00"))
        freight_allocated = Decimal("0.00")
        try:
            inbound_no = self.inventory_service.next_inbound_no(
                company_id=company_id,
                inbound_type=InboundType.CG,
                warehouse_id=po.warehouse_id,
                biz_date=payload.biz_date,
                commit=False,
            )
            for rec in payload.items:
                po_item = po_items.get(rec.purchase_item_id)
                if po_item is None:
                    raise NotFoundError(f"采购明细 {rec.purchase_item_id} 不存在")
                new_inbound = Decimal(po_item.inbound_qty or Decimal("0")) + rec.inbound_qty
                if new_inbound > Decimal(po_item.quantity):
                    raise BusinessError(f"SKU({po_item.sku_id}) 入库数量超出采购数量")
                po_item.inbound_qty = new_inbound

                unit_cost = Decimal(po_item.unit_price)
                if freight_total > 0 and Decimal(rec.inbound_qty) > 0:
                    if goods_total > 0:
                        share = (
                            freight_total
                            * (Decimal(rec.inbound_qty) * unit_cost / goods_total)
                        ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                    elif qty_total > 0:
                        share = (
                            freight_total * (Decimal(rec.inbound_qty) / qty_total)
                        ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                    else:
                        share = Decimal("0.0000")
                    freight_allocated += share
                    unit_cost = (unit_cost + share / Decimal(rec.inbound_qty)).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )

                batch_dict = self.inventory_service.inbound_batch(
                    company_id=company_id,
                    payload=BatchInboundSchema(
                        warehouse_id=po.warehouse_id,
                        sku_id=po_item.sku_id,
                        inbound_type=InboundType.CG,
                        inbound_no=inbound_no,
                        batch_no=(rec.batch_no or "").strip(),
                        supplier_id=po.supplier_id,
                        qty=rec.inbound_qty,
                        purchase_price=unit_cost,
                        purchase_order_id=po.id,
                        purchase_item_id=po_item.id,
                        tracking_no=payload.tracking_no,
                        goods_name=rec.goods_name,
                        spec=rec.spec,
                        weight=rec.weight,
                        production_date=rec.production_date,
                        expire_date=rec.expire_date,
                        biz_date=payload.biz_date,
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
            AuthService.record_audit(
                company_id=company_id,
                operator_id=operator_id,
                module="purchase",
                action="receive",
                biz_id=po.id,
                detail={
                    "purchase_no": po.purchase_no,
                    "inbound_no": inbound_no,
                    "idempotency_key": idem_key,
                    "batch_count": len(created_batches),
                    "all_received": all_received,
                    "freight_allocated": str(freight_allocated),
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        return {
            "inbound_no": inbound_no,
            "purchase_order": po.to_dict(),
            "received_batches": created_batches,
        }
