"""Purchase service: full CRUD, receiving, and cancellation over `purchase_order`."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import func, select, update

from app.core.constants import (
    DELETED_AT_ZERO,
    DocPrefix,
    InboundType,
    InventoryRefType,
    PurchaseStatus,
    SupplierClaimStatus,
)
from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.extensions import db
from app.models.contract import Contract
from app.models.inventory import InventoryBatch
from app.models.org import Employee, Warehouse
from app.models.partner import Supplier, SupplierQuote
from app.models.product import Product, ProductSku
from app.models.purchase import PurchaseOrder, PurchaseOrderItem, SupplierClaim
from app.schemas.inventory import BatchInboundSchema
from app.schemas.purchase import (
    PurchaseOrderCreateSchema,
    PurchaseOrderQuerySchema,
    PurchaseOrderUpdateSchema,
    PurchaseReceiveSchema,
)
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService
from app.services.inventory_service import InventoryService
from app.utils.codegen import next_doc_no
from app.utils.date_util import today_business
from app.utils.query_util import escape_like
from app.utils.unit_util import (
    normalize_weight_to_kg,
    resolve_stock_deduct_qty,
    sku_unit_scale_factor,
)


class PurchaseService:
    """Procurement order creation, querying, partial/full batch receipt, and cancellation."""

    def __init__(self) -> None:
        self.inventory_service = InventoryService()

    def _resolve_purchaser_name(
        self,
        *,
        employee_id: int | None,
        username: str = "",
    ) -> str:
        """Resolve purchaser display name from current logged-in user (employee name -> username)."""
        if employee_id is not None:
            emp_name = db.session.scalar(
                select(Employee.name).where(
                    Employee.id == employee_id,
                    )
            )
            if emp_name:
                return str(emp_name)
        return (username or "").strip()

    def _enrich_purchase_orders(
        self, *, rows: list[PurchaseOrder]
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
                    Warehouse.id.in_(warehouse_ids),
                )
            ).all()
            warehouse_map = {int(wid): str(name) for wid, name in wh_rows if name}

        contract_ids = {r.contract_id for r in rows if r.contract_id is not None}
        contract_map: dict[int, str] = {}
        if contract_ids:
            ct_rows = db.session.execute(
                select(Contract.id, Contract.contract_no).where(
                    Contract.id.in_(contract_ids),
                )
            ).all()
            contract_map = {int(cid): str(cno) for cid, cno in ct_rows if cno}

        po_ids = [r.id for r in rows]
        item_progress: dict[int, tuple[int, int]] = {}
        if po_ids:
            for pid, qty, in_qty in db.session.execute(
                select(
                    PurchaseOrderItem.purchase_id,
                    PurchaseOrderItem.quantity,
                    PurchaseOrderItem.inbound_qty,
                ).where(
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
            d["contract_no"] = contract_map.get(r.contract_id, "") if r.contract_id else ""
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

    def _assert_purchase_targets(
        self, *, payload
    ) -> tuple[dict[int, ProductSku], dict[int, SupplierQuote]]:
        """Reject purchase orders pointing at suppliers / warehouses / SKUs outside the tenant or disabled."""
        supplier = db.session.scalars(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if supplier is None:
            raise NotFoundError(f"供应商 #{payload.supplier_id} 不存在或已删除")
        if int(supplier.status or 0) != 1:
            raise BusinessError(f"供应商「{supplier.supplier_name}」已停用，禁止下采购单")

        if payload.warehouse_id and payload.warehouse_id > 0:
            warehouse = db.session.scalars(
                select(Warehouse).where(
                    Warehouse.id == payload.warehouse_id,
                    Warehouse.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if warehouse is None:
                raise NotFoundError(f"收货仓库 #{payload.warehouse_id} 不存在或已删除")
            if int(warehouse.is_enable or 0) != 1:
                raise BusinessError(f"收货仓库「{warehouse.warehouse_name}」已停用，禁止作为采购收货仓")

        sku_ids = {int(i.sku_id) for i in payload.items}
        sku_rows = db.session.scalars(
            select(ProductSku).where(
                ProductSku.id.in_(sku_ids),
                ProductSku.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        sku_map = {int(s.id): s for s in sku_rows}
        missing = sorted(sku_ids - set(sku_map.keys()))
        if missing:
            raise NotFoundError(f"采购 SKU 不存在或已删除: {', '.join(str(s) for s in missing)}")
        disabled_skus = [s.sku_code for s in sku_rows if int(s.status or 0) != 1]
        if disabled_skus:
            raise BusinessError(f"采购 SKU 已停用，禁止采购: {', '.join(disabled_skus)}")

        quote_ids = {int(i.quote_id) for i in payload.items if i.quote_id is not None}
        quote_map: dict[int, SupplierQuote] = {}
        if quote_ids:
            today = today_business()
            quote_map = {
                int(q.id): q
                for q in db.session.scalars(
                    select(SupplierQuote).where(
                        SupplierQuote.id.in_(quote_ids),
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
                if int(q.status or 0) != 1:
                    raise BusinessError(f"报价单 #{item_in.quote_id} 已失效/停用，不可关联采购")
                if q.valid_start_date is not None and q.valid_start_date > today:
                    raise BusinessError(f"报价单 #{item_in.quote_id} 尚未生效（生效日 {q.valid_start_date}）")
                if q.valid_end_date is not None and q.valid_end_date < today:
                    raise BusinessError(f"报价单 #{item_in.quote_id} 已过期（截止日 {q.valid_end_date}）")
        return sku_map, quote_map

    def _get_po_locked(self, *, po_id: int) -> PurchaseOrder:
        conditions = (
            PurchaseOrder.id == po_id,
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
        payload: PurchaseOrderCreateSchema,
        employee_id: int | None = None,
        username: str = "",
    ) -> dict[str, Any]:
        purchaser_name = self._resolve_purchaser_name(
            employee_id=employee_id,
            username=username,
        )
        sku_map, quote_map = self._assert_purchase_targets(payload=payload)
        try:
            bound_contract = None
            if payload.contract_id is not None:
                from app.services.contract_service import ContractService

                bound_contract = ContractService.bind_purchase_order_contract(
                    contract_id=payload.contract_id,
                    supplier_id=payload.supplier_id,
                )

            po = PurchaseOrder(
                purchase_no=next_doc_no(prefix=DocPrefix.PURCHASE.value),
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
                contract_id=bound_contract.id if bound_contract is not None else None,
            )
            db.session.add(po)
            db.session.flush()

            total = Decimal("0.00")
            items: list[PurchaseOrderItem] = []
            unit_conversions_log: list[dict[str, Any]] = []
            for item_in in payload.items:
                sku = sku_map[int(item_in.sku_id)]
                base_unit = (sku.base_unit or "").strip()
                input_unit = (item_in.unit or "").strip()
                orig_qty = Decimal(item_in.quantity)
                if input_unit and base_unit:
                    qty_dec = resolve_stock_deduct_qty(
                        orig_qty,
                        input_unit,
                        base_unit=base_unit,
                        aux_unit=sku.aux_unit,
                        unit_conversion=sku.unit_conversion,
                        context_label=f"采购 SKU({sku.sku_code})",
                    )
                    unit_scale = sku_unit_scale_factor(
                        input_unit,
                        base_unit,
                        base_unit=base_unit,
                        aux_unit=sku.aux_unit,
                        unit_conversion=sku.unit_conversion,
                        strict=True,
                    )
                    if input_unit.lower() != base_unit.lower():
                        unit_conversions_log.append(
                            {
                                "sku_id": sku.id,
                                "input_qty": str(orig_qty),
                                "input_unit": input_unit,
                                "base_qty": str(qty_dec),
                                "base_unit": base_unit,
                            }
                        )
                else:
                    qty_dec = orig_qty.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                    unit_scale = Decimal("1")

                if item_in.total_price is not None:
                    total_price = Decimal(item_in.total_price).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    unit_price = (total_price / qty_dec).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                elif item_in.unit_price is not None:
                    raw_unit_price = Decimal(item_in.unit_price)
                    if unit_scale == Decimal("1"):
                        unit_price = raw_unit_price.quantize(
                            Decimal("0.0001"), rounding=ROUND_HALF_UP
                        )
                        total_price = (qty_dec * unit_price).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                    else:
                        total_price = (orig_qty * raw_unit_price).quantize(
                            Decimal("0.01"), rounding=ROUND_HALF_UP
                        )
                        unit_price = (raw_unit_price / unit_scale).quantize(
                            Decimal("0.0001"), rounding=ROUND_HALF_UP
                        )
                elif item_in.quote_id is not None:
                    # 关联有效报价且未手动覆盖价格：由后端权威按报价单基准单价计算总价
                    quote = quote_map[int(item_in.quote_id)]
                    unit_price = Decimal(quote.quote_price).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )
                    total_price = (qty_dec * unit_price).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                else:
                    raise BusinessError("采购总价、采购单价或有效报价至少提供一项")

                total += total_price
                item = PurchaseOrderItem(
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
            audit_detail: dict[str, Any] = {
                "purchase_no": po.purchase_no,
                "supplier_id": po.supplier_id,
                "warehouse_id": po.warehouse_id,
                "total_amount": str(po.total_amount),
                "shipping_fee": str(po.shipping_fee or Decimal("0.00")),
                "item_count": len(items),
            }
            if unit_conversions_log:
                audit_detail["unit_conversions"] = unit_conversions_log
            if bound_contract is not None:
                audit_detail["contract_id"] = bound_contract.id
                audit_detail["contract_no"] = bound_contract.contract_no
                AuthService.record_audit(
                    operator_id=employee_id,
                    module="contract",
                    action="link_purchase",
                    biz_id=bound_contract.id,
                    detail={
                        "contract_no": bound_contract.contract_no,
                        "purchase_order_id": po.id,
                        "purchase_no": po.purchase_no,
                        "status": bound_contract.status,
                    },
                )
            AuthService.record_audit(
                operator_id=employee_id,
                module="purchase",
                action="create",
                biz_id=po.id,
                detail=audit_detail,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        res = self._enrich_purchase_orders(rows=[po])[0]
        res["items"] = [i.to_dict() for i in items]
        return res

    def list_purchase_orders(
        self,
        *,
        query: PurchaseOrderQuerySchema,
    ) -> tuple[list[dict[str, Any]], int, dict[str, Any]]:
        dim_stmt = select(PurchaseOrder).where(
            PurchaseOrder.deleted_at == DELETED_AT_ZERO,
        )
        if query.supplier_id is not None:
            dim_stmt = dim_stmt.where(PurchaseOrder.supplier_id == query.supplier_id)
        if query.warehouse_id is not None:
            dim_stmt = dim_stmt.where(PurchaseOrder.warehouse_id == query.warehouse_id)
        if query.employee_id is not None:
            dim_stmt = dim_stmt.where(PurchaseOrder.employee_id == query.employee_id)
        if query.start_date is not None:
            dim_stmt = dim_stmt.where(
                PurchaseOrder.created_at >= datetime.combine(query.start_date, time.min)
            )
        if query.end_date is not None:
            dim_stmt = dim_stmt.where(
                PurchaseOrder.created_at <= datetime.combine(query.end_date, time.max)
            )
        if query.keyword:
            like = escape_like(query.keyword)
            sup_match_ids = select(Supplier.id).where(
                Supplier.deleted_at == DELETED_AT_ZERO,
                (Supplier.supplier_name.ilike(like, escape="\\") | Supplier.supplier_code.ilike(like, escape="\\")),
            )
            sku_match_po_ids = (
                select(PurchaseOrderItem.purchase_id)
                .join(ProductSku, ProductSku.id == PurchaseOrderItem.sku_id)
                .join(Product, Product.id == ProductSku.product_id)
                .where(
                    PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                    (
                        ProductSku.sku_code.ilike(like, escape="\\")
                        | Product.product_name.ilike(like, escape="\\")
                        | ProductSku.cas_no.ilike(like, escape="\\")
                    ),
                )
            )
            dim_stmt = dim_stmt.where(
                PurchaseOrder.purchase_no.ilike(like, escape="\\")
                | PurchaseOrder.purchaser_name.ilike(like, escape="\\")
                | PurchaseOrder.remark.ilike(like, escape="\\")
                | PurchaseOrder.supplier_id.in_(sup_match_ids)
                | PurchaseOrder.id.in_(sku_match_po_ids)
            )

        today = today_business()
        stmt = dim_stmt
        if query.status is not None:
            stmt = stmt.where(PurchaseOrder.status == query.status)
        if query.overdue_only:
            stmt = stmt.where(
                PurchaseOrder.status.in_(
                    (PurchaseStatus.PENDING_INBOUND.value, PurchaseStatus.PARTIAL_INBOUND.value)
                ),
                PurchaseOrder.expect_arrive_date.is_not(None),
                PurchaseOrder.expect_arrive_date < today,
            )

        # 维度级全局统计：跟随供应商/仓库/日期/关键词，不跟随状态/仅超期切页，避免切状态把兄弟 KPI 归零
        dim_sub = dim_stmt.subquery()
        pending_count = int(
            db.session.scalar(
                select(func.count(dim_sub.c.id)).where(
                    dim_sub.c.status == PurchaseStatus.PENDING_INBOUND.value
                )
            )
            or 0
        )
        partial_count = int(
            db.session.scalar(
                select(func.count(dim_sub.c.id)).where(
                    dim_sub.c.status == PurchaseStatus.PARTIAL_INBOUND.value
                )
            )
            or 0
        )
        overdue_count = int(
            db.session.scalar(
                select(func.count(dim_sub.c.id)).where(
                    dim_sub.c.status.in_(
                        (PurchaseStatus.PENDING_INBOUND.value, PurchaseStatus.PARTIAL_INBOUND.value)
                    ),
                    dim_sub.c.expect_arrive_date.is_not(None),
                    dim_sub.c.expect_arrive_date < today,
                )
            )
            or 0
        )
        total_amount = Decimal(
            db.session.scalar(
                select(
                    func.coalesce(
                        func.sum(
                            func.coalesce(dim_sub.c.total_amount, Decimal("0.00"))
                            + func.coalesce(dim_sub.c.shipping_fee, Decimal("0.00"))
                        ),
                        Decimal("0.00"),
                    )
                ).where(dim_sub.c.status != PurchaseStatus.CANCELLED.value)
            )
            or Decimal("0.00")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        summary = {
            "pending_count": pending_count,
            "partial_count": partial_count,
            "overdue_count": overdue_count,
            "total_amount": str(total_amount),
        }

        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(PurchaseOrder.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_purchase_orders(rows=rows), total, summary

    def get_purchase_detail(self, *, po_id: int) -> dict[str, Any]:
        po = db.session.scalars(
            select(PurchaseOrder).where(
                PurchaseOrder.id == po_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if po is None:
            raise NotFoundError("采购单不存在")
        items = db.session.scalars(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.purchase_id == po.id,
                PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        batches = db.session.scalars(
            select(InventoryBatch).where(
                InventoryBatch.purchase_order_id == po.id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        data = self._enrich_purchase_orders(rows=[po])[0]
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
        po_id: int,
        payload: PurchaseOrderUpdateSchema,
    ) -> dict[str, Any]:
        po = self._get_po_locked(po_id=po_id)
        if po.status in {PurchaseStatus.ALL_INBOUND.value, PurchaseStatus.CANCELLED.value}:
            raise BusinessError("已完成入库或已取消的采购单不允许编辑")
        if payload.warehouse_id is not None and payload.warehouse_id != po.warehouse_id:
            if po.status == PurchaseStatus.PARTIAL_INBOUND.value:
                raise BusinessError("已有入库记录的采购单不允许修改收货仓库")
            if payload.warehouse_id > 0:
                warehouse = db.session.scalars(
                    select(Warehouse).where(
                        Warehouse.id == payload.warehouse_id,
                        Warehouse.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if warehouse is None:
                    raise NotFoundError(f"收货仓库 #{payload.warehouse_id} 不存在或已删除")
                if int(warehouse.is_enable or 0) != 1:
                    raise BusinessError(
                        f"收货仓库「{warehouse.warehouse_name}」已停用，禁止改派为采购收货仓"
                    )
        if payload.shipping_fee is not None and po.status == PurchaseStatus.PARTIAL_INBOUND.value:
            raise BusinessError("已部分入库的采购单不允许修改运费，以免批次分摊成本失真")
        updates = payload.model_dump(exclude_none=True)
        for k, v in updates.items():
            setattr(po, k, v)
        if "expect_arrive_date" in payload.model_fields_set and payload.expect_arrive_date is None:
            po.expect_arrive_date = None
            updates["expect_arrive_date"] = None
        AuthService.record_audit(
            module="purchase",
            action="update",
            biz_id=po.id,
            detail={"purchase_no": po.purchase_no, "fields": list(updates.keys())},
        )
        db.session.commit()
        return po.to_dict()

    def _assert_no_active_claim(self, *, po_id: int, action: str) -> None:
        """采购单存在未作废的供应商索赔时禁止取消/删除，避免索赔单变成孤儿关联。"""
        active_claim = db.session.scalar(
            select(SupplierClaim.id).where(
                SupplierClaim.purchase_order_id == po_id,
                SupplierClaim.deleted_at == DELETED_AT_ZERO,
                SupplierClaim.status != SupplierClaimStatus.CANCELLED.value,
            )
        )
        if active_claim is not None:
            raise BusinessError(
                f"该采购单存在未作废的供应商索赔（#{active_claim}），不允许{action}；"
                "请先作废或处理完索赔单"
            )

    def cancel_purchase_order(self, *, po_id: int) -> dict[str, Any]:
        po = self._get_po_locked(po_id=po_id)
        if po.status != PurchaseStatus.PENDING_INBOUND.value:
            raise BusinessError("仅待入库状态的采购单可直接取消")
        self._assert_no_active_claim(po_id=po.id, action="取消")
        po.status = PurchaseStatus.CANCELLED.value
        AuthService.record_audit(
            module="purchase",
            action="cancel",
            biz_id=po.id,
            detail={"purchase_no": po.purchase_no},
        )
        db.session.commit()
        return po.to_dict()

    def delete_purchase_order(self, *, po_id: int) -> None:
        po = self._get_po_locked(po_id=po_id)
        if po.status in {PurchaseStatus.PARTIAL_INBOUND.value, PurchaseStatus.ALL_INBOUND.value}:
            raise BusinessError("已有入库记录的采购单不允许删除")
        self._assert_no_active_claim(po_id=po.id, action="删除")
        po.soft_delete()
        po_items = db.session.scalars(
            select(PurchaseOrderItem).where(
                PurchaseOrderItem.purchase_id == po.id,
                PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        for item in po_items:
            item.soft_delete()
        AuthService.record_audit(
            module="purchase",
            action="delete",
            biz_id=po.id,
            detail={"purchase_no": po.purchase_no},
        )
        db.session.commit()

    def receive_purchase_order(
        self,
        *,
        po_id: int,
        payload: PurchaseReceiveSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        po = self._get_po_locked(po_id=po_id)
        if po.status == PurchaseStatus.CANCELLED.value:
            raise BusinessError("已取消的采购单不能入库")
        if po.status == PurchaseStatus.ALL_INBOUND.value:
            raise BusinessError("该采购单已全部入库，不能重复入库")

        normalized_weights: list[Decimal] = [
            normalize_weight_to_kg(rec.weight, rec.weight_unit) for rec in payload.items
        ]
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_biz_type = f"purchase_receive:{po.id}"
        fingerprint_payload = {
            "po_id": po.id,
            "tracking_no": payload.tracking_no.strip(),
            "biz_date": payload.biz_date.isoformat() if payload.biz_date else None,
            "remark": payload.remark.strip(),
            "items": [
                {
                    "purchase_item_id": rec.purchase_item_id,
                    "inbound_qty": rec.inbound_qty,
                    "batch_no": (rec.batch_no or "").strip(),
                    "goods_name": rec.goods_name.strip(),
                    "spec": rec.spec.strip(),
                    "weight_kg": w_kg,
                    "production_date": rec.production_date.isoformat() if rec.production_date else None,
                    "expire_date": rec.expire_date.isoformat() if rec.expire_date else None,
                }
                for rec, w_kg in zip(payload.items, normalized_weights)
            ],
        }
        request_fingerprint = IdempotencyService.build_auto_key(
            biz_type=idem_biz_type,
            fingerprint_payload=fingerprint_payload,
        )
        idem_key, dup_idem_id, is_explicit_idem = IdempotencyService.check_key(
            biz_type=idem_biz_type,
            explicit_key=explicit_idem_key,
            fingerprint_payload=fingerprint_payload,
            conflict_label="采购入库",
        )
        if dup_idem_id is not None:
            # 显式键重放：同请求体重试优先返回首次入库结果，避免超时重试只收到 409 而无法回显；
            # 同键不同体（指纹不一致）时 replay 返回 None，继续按冲突 409 处理。
            cached = IdempotencyService.replay_response(
                biz_type=idem_biz_type,
                effective_key=idem_key,
                expected_fingerprint=request_fingerprint,
            )
            if cached is not None:
                return cached
            raise ConflictError(f"采购入库幂等键「{idem_key}」已处理，已拦截防重复入库")

        item_stmt = (
            select(PurchaseOrderItem)
            .where(
                PurchaseOrderItem.purchase_id == po.id,
                PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(PurchaseOrderItem.id.asc())
        )
        if db.engine.dialect.name != "sqlite":
            item_stmt = item_stmt.with_for_update()
        po_items = {item.id: item for item in db.session.scalars(item_stmt).all()}

        created_batches: list[dict[str, Any]] = []
        inbound_no = ""
        # 采购运费按货款金额比例摊入批次成本；若为 0 元赠品采购单，按数量比例分摊确保运费不丢失
        goods_total = sum(
            (Decimal(i.total_price or Decimal("0.00")) for i in po_items.values()),
            Decimal("0.00"),
        )
        qty_total = sum(
            (Decimal(i.quantity or 0) for i in po_items.values()),
            Decimal("0.0000"),
        )
        freight_total = Decimal(po.shipping_fee or Decimal("0.00"))
        freight_allocated = Decimal("0.0000")
        try:
            receive_entries: list[tuple[int, Any, Decimal, PurchaseOrderItem]] = []
            for orig_idx, (rec, weight_kg) in enumerate(zip(payload.items, normalized_weights)):
                po_item = po_items.get(rec.purchase_item_id)
                if po_item is None:
                    raise NotFoundError(f"采购明细 {rec.purchase_item_id} 不存在")
                receive_entries.append((orig_idx, rec, weight_kg, po_item))

            receive_entries.sort(
                key=lambda entry: self.inventory_service.batch_lock_sort_key(
                    po.warehouse_id, entry[3].sku_id, entry[1].batch_no, entry[0]
                )
            )

            IdempotencyService.record_key(
                biz_type=idem_biz_type,
                effective_key=idem_key,
                biz_id=po.id,
                is_explicit=is_explicit_idem,
                conflict_label="采购入库幂等键",
            )

            inbound_no = self.inventory_service.next_inbound_no(
                inbound_type=InboundType.CG,
                warehouse_id=po.warehouse_id,
                biz_date=payload.biz_date,
                commit=False,
            )
            ordered_batches: list[dict[str, Any] | None] = [None] * len(receive_entries)
            for orig_idx, rec, weight_kg, po_item in receive_entries:
                new_inbound = Decimal(po_item.inbound_qty or Decimal("0")) + rec.inbound_qty
                if new_inbound > Decimal(po_item.quantity):
                    raise BusinessError(f"SKU({po_item.sku_id}) 入库数量超出采购数量")
                po_item.inbound_qty = new_inbound

                base_unit_cost = Decimal(po_item.unit_price)
                unit_cost = base_unit_cost
                if freight_total > 0 and Decimal(rec.inbound_qty) > 0:
                    if goods_total > 0:
                        # 高精度直算单位运费摊销，避免两次中间 quantize 引入舍入误差
                        unit_freight = freight_total * base_unit_cost / goods_total
                        share = (unit_freight * Decimal(rec.inbound_qty)).quantize(
                            Decimal("0.0001"), rounding=ROUND_HALF_UP
                        )
                    elif qty_total > 0:
                        unit_freight = freight_total / qty_total
                        share = (unit_freight * Decimal(rec.inbound_qty)).quantize(
                            Decimal("0.0001"), rounding=ROUND_HALF_UP
                        )
                    else:
                        unit_freight = Decimal("0.0000")
                        share = Decimal("0.0000")
                    freight_allocated += share
                    unit_cost = (base_unit_cost + unit_freight).quantize(
                        Decimal("0.0001"), rounding=ROUND_HALF_UP
                    )

                batch_dict = self.inventory_service.inbound_batch(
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
                        weight=weight_kg,
                        weight_unit="kg",
                        production_date=rec.production_date,
                        expire_date=rec.expire_date,
                        biz_date=payload.biz_date,
                        ref_type=InventoryRefType.PURCHASE.value,
                        ref_id=po.id,
                        remark=(payload.remark or "")[:255],
                    ),
                    operator_id=operator_id,
                    commit=False,
                )
                ordered_batches[orig_idx] = batch_dict
            created_batches = [b for b in ordered_batches if b is not None]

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
            result = {
                "inbound_no": inbound_no,
                "purchase_order": po.to_dict(),
                "received_batches": created_batches,
            }
            IdempotencyService.save_response(
                biz_type=idem_biz_type,
                effective_key=idem_key,
                response_data=result,
                request_fingerprint=request_fingerprint,
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise

        return result
