"""Purchase return-to-supplier orders and supplier claim ledger.

业务口径（2026-12-23 老板确认）：
- 退供单走 待审批 -> 已批准 -> 已出库 -> 供应商签收 -> 已结案，出库前可取消/驳回；
- 实际出库时按指定批次扣减实物库存（次品隔离锁定量优先），库存不足整事务回滚；
- 索赔/扣款独立成台账，可关联退供单、采购单，也可“货不退仅扣款”，支持分次核销。
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import func, select, update

from app.core.constants import (
    DELETED_AT_ZERO,
    DocPrefix,
    PurchaseReturnStatus,
    PurchaseStatus,
    SupplierClaimStatus,
)
from app.core.exceptions import BusinessError, ConflictError, NotFoundError
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.models.org import Warehouse
from app.models.partner import Supplier
from app.models.product import Product, ProductSku
from app.models.purchase import (
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseReturnItem,
    PurchaseReturnOrder,
    SupplierClaim,
    SupplierClaimSettlement,
)
from app.schemas.purchase import (
    PurchaseReturnCreateSchema,
    PurchaseReturnQuerySchema,
    PurchaseReturnReceiveSchema,
    PurchaseReturnShipSchema,
    SupplierClaimCreateSchema,
    SupplierClaimQuerySchema,
    SupplierClaimSettleSchema,
)
from app.services.auth_service import AuthService
from app.services.inventory_service import InventoryService
from app.utils.codegen import next_doc_no
from app.utils.date_util import business_now
from app.utils.unit_util import resolve_stock_deduct_qty
from app.utils.query_util import escape_like
from app.utils.tx_util import transactional

_Q4 = Decimal("0.0001")
_Q2 = Decimal("0.01")


def _now():
    return business_now().replace(tzinfo=None, microsecond=0)


class PurchaseReturnService:
    """退供应商出库、签收跟踪与供应商索赔核销。"""

    def __init__(self) -> None:
        self.inventory_service = InventoryService()

    # ------------------------------------------------------------------
    # 退供单
    # ------------------------------------------------------------------

    def _get_return_locked(self, *, return_id: int) -> PurchaseReturnOrder:
        conditions = (
            PurchaseReturnOrder.id == return_id,
            PurchaseReturnOrder.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(PurchaseReturnOrder).where(*conditions)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(PurchaseReturnOrder)
                .where(*conditions)
                .values(updated_at=PurchaseReturnOrder.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update()
        order = db.session.scalars(stmt).first()
        if order is None:
            raise NotFoundError("采购退货单不存在")
        return order

    def _resolve_lines(
        self, *, payload: PurchaseReturnCreateSchema
    ) -> tuple[int | None, list[dict[str, Any]]]:
        supplier = db.session.scalars(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if supplier is None:
            raise NotFoundError(f"供应商 #{payload.supplier_id} 不存在或已删除")

        warehouse = db.session.scalars(
            select(Warehouse).where(
                Warehouse.id == payload.warehouse_id,
                Warehouse.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if warehouse is None:
            raise NotFoundError(f"退货出库仓库 #{payload.warehouse_id} 不存在或已删除")

        po_id = payload.purchase_order_id
        if po_id is not None:
            po = db.session.scalars(
                select(PurchaseOrder).where(
                    PurchaseOrder.id == po_id,
                    PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if po is None:
                raise NotFoundError(f"关联采购单 #{po_id} 不存在")
            if int(po.supplier_id) != int(payload.supplier_id):
                raise BusinessError("关联采购单的供应商与退货供应商不一致")
            if int(po.status) == int(PurchaseStatus.CANCELLED):
                raise BusinessError("关联采购单已取消，不能登记退供")

        sku_ids = {int(i.sku_id) for i in payload.items}
        batch_ids = {int(i.batch_id) for i in payload.items}
        sku_map = {
            int(s.id): s
            for s in db.session.scalars(
                select(ProductSku).where(
                    ProductSku.id.in_(sku_ids),
                    ProductSku.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        batch_map = {
            int(b.id): b
            for b in db.session.scalars(
                select(InventoryBatch).where(
                    InventoryBatch.id.in_(batch_ids),
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        pi_ids = {int(i.purchase_item_id) for i in payload.items if i.purchase_item_id}
        pi_map = {
            int(p.id): p
            for p in db.session.scalars(
                select(PurchaseOrderItem).where(
                    PurchaseOrderItem.id.in_(pi_ids),
                    PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }

        resolved: list[dict[str, Any]] = []
        # 跨行记录每行实际归属的采购单，防同一单退货明细混挂不同采购单/供应商的明细。
        line_po_ids: set[int] = set()
        # 批次维度的累计退货量：同一批次拆成多行时要合并校验可退库存，
        # 否则逐行各自校验都能通过，合计却超过批次实物库存。
        batch_requested: dict[int, Decimal] = {}
        for line in payload.items:
            sku = sku_map.get(int(line.sku_id))
            if sku is None:
                raise NotFoundError(f"退货 SKU #{line.sku_id} 不存在或已删除")
            batch = batch_map.get(int(line.batch_id))
            if batch is None:
                raise NotFoundError(f"退货批次 #{line.batch_id} 不存在或已删除")
            if int(batch.warehouse_id) != int(payload.warehouse_id):
                raise BusinessError(f"批次 {batch.batch_no} 不属于所选出库仓库")
            if int(batch.sku_id) != int(line.sku_id):
                raise BusinessError(f"批次 {batch.batch_no} 与退货 SKU 不匹配")
            if int(batch.supplier_id) != int(payload.supplier_id):
                raise BusinessError(
                    f"批次 {batch.batch_no} 的来源供应商不是当前退货供应商，不能退给该供应商"
                )

            base_unit = (sku.base_unit or "").strip()
            input_unit = (line.unit or "").strip()
            if input_unit and base_unit and input_unit.lower() != base_unit.lower():
                stock_qty = resolve_stock_deduct_qty(
                    Decimal(line.quantity),
                    input_unit,
                    base_unit=base_unit,
                    aux_unit=sku.aux_unit,
                    unit_conversion=sku.unit_conversion,
                    context_label=f"退供 SKU({sku.sku_code})",
                )
            else:
                stock_qty = Decimal(line.quantity).quantize(_Q4, rounding=ROUND_HALF_UP)

            batch_id_int = int(line.batch_id)
            batch_requested[batch_id_int] = (
                batch_requested.get(batch_id_int, Decimal("0")) + stock_qty
            )
            available_total = Decimal(batch.available_qty) + Decimal(batch.locked_qty)
            if batch_requested[batch_id_int] > available_total:
                raise BusinessError(
                    f"批次 {batch.batch_no} 实物库存不足：现存 {available_total}，"
                    f"本单累计退货 {batch_requested[batch_id_int]}"
                )

            if line.purchase_item_id is not None:
                pi = pi_map.get(int(line.purchase_item_id))
                if pi is None:
                    raise NotFoundError(f"采购明细 #{line.purchase_item_id} 不存在")
                if int(pi.sku_id) != int(line.sku_id):
                    raise BusinessError("采购明细与退货 SKU 不匹配")
                source_row = db.session.execute(
                    select(
                        PurchaseOrder.supplier_id,
                        PurchaseOrder.status,
                    ).where(
                        PurchaseOrder.id == pi.purchase_id,
                        PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if source_row is None:
                    raise NotFoundError("采购明细关联的采购单不存在或已删除")
                source_supplier_id, source_status = source_row
                if int(source_supplier_id) != int(payload.supplier_id):
                    raise BusinessError("采购明细所属采购单的供应商与退货供应商不一致")
                if source_status is not None and int(source_status) == int(
                    PurchaseStatus.CANCELLED
                ):
                    raise BusinessError("采购明细所属采购单已取消，不能登记退供")
                if po_id is not None and int(pi.purchase_id) != int(po_id):
                    raise BusinessError("退货明细关联的采购单与单头采购单不一致")
                line_po_ids.add(int(pi.purchase_id))

            unit_cost = Decimal(batch.purchase_price or 0).quantize(_Q4)
            cost_amount = (stock_qty * unit_cost).quantize(_Q2, rounding=ROUND_HALF_UP)
            resolved.append(
                {
                    "purchase_item_id": line.purchase_item_id,
                    "sku_id": int(line.sku_id),
                    "batch_id": int(line.batch_id),
                    "quantity": Decimal(line.quantity).quantize(_Q4),
                    "stock_qty": stock_qty,
                    "unit": input_unit or base_unit,
                    "unit_cost": unit_cost,
                    "cost_amount": cost_amount,
                    "reason": line.reason or "",
                }
            )

        # 明细跨行一致性：一张退供单只能挂同一采购单；单头未指定时若明细一致则回填。
        if len(line_po_ids) > 1:
            raise BusinessError("退货明细关联了多个采购单，请拆成多张退供单")
        if po_id is None and len(line_po_ids) == 1:
            po_id = next(iter(line_po_ids))
        return po_id, resolved

    def create_return(
        self,
        *,
        payload: PurchaseReturnCreateSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        po_id, lines = self._resolve_lines(payload=payload)
        try:
            order = PurchaseReturnOrder(
                return_no=next_doc_no(prefix=DocPrefix.PURCHASE_RETURN.value),
                supplier_id=payload.supplier_id,
                warehouse_id=payload.warehouse_id,
                purchase_order_id=po_id,
                status=PurchaseReturnStatus.PENDING_APPROVAL.value,
                return_reason=payload.return_reason or "",
                remark=payload.remark or "",
                total_qty=sum((ln["stock_qty"] for ln in lines), Decimal("0")).quantize(_Q4),
                total_cost_amount=sum(
                    (ln["cost_amount"] for ln in lines), Decimal("0.00")
                ).quantize(_Q2),
            )
            db.session.add(order)
            db.session.flush()

            for ln in lines:
                db.session.add(
                    PurchaseReturnItem(
                        return_id=order.id,
                        purchase_item_id=ln["purchase_item_id"],
                        sku_id=ln["sku_id"],
                        batch_id=ln["batch_id"],
                        quantity=ln["quantity"],
                        stock_qty=ln["stock_qty"],
                        unit=ln["unit"],
                        unit_cost=ln["unit_cost"],
                        cost_amount=ln["cost_amount"],
                        reason=ln["reason"],
                    )
                )

            AuthService.record_audit(
                operator_id=operator_id,
                module="purchase",
                action="return_create",
                biz_id=order.id,
                detail={
                    "return_no": order.return_no,
                    "supplier_id": order.supplier_id,
                    "warehouse_id": order.warehouse_id,
                    "purchase_order_id": po_id,
                    "total_qty": str(order.total_qty),
                    "total_cost_amount": str(order.total_cost_amount),
                    "item_count": len(lines),
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return self.get_return(return_id=order.id)

    def _assert_no_active_claims(self, *, return_id: int, action_label: str) -> None:
        active_claims = list(
            db.session.scalars(
                select(SupplierClaim.claim_no)
                .where(
                    SupplierClaim.purchase_return_id == return_id,
                    SupplierClaim.deleted_at == DELETED_AT_ZERO,
                    SupplierClaim.status != SupplierClaimStatus.CANCELLED.value,
                )
                .order_by(SupplierClaim.id.asc())
            ).all()
        )
        if active_claims:
            joined = "、".join(str(no) for no in active_claims[:3])
            suffix = f" 等 {len(active_claims)} 笔" if len(active_claims) > 3 else ""
            raise BusinessError(
                f"该退货单已关联有效索赔单（{joined}{suffix}），"
                f"请先作废未核销索赔单后再{action_label}"
            )

    def _transition(
        self,
        *,
        return_id: int,
        operator_id: int | None,
        expected: set[PurchaseReturnStatus],
        target: PurchaseReturnStatus,
        action: str,
        audit_detail: dict[str, Any] | None = None,
        record_audit: bool = True,
    ) -> PurchaseReturnOrder:
        order = self._get_return_locked(return_id=return_id)
        current = PurchaseReturnStatus(order.status)
        if current not in expected:
            raise BusinessError(
                f"当前状态「{order.status}」不允许该操作，"
                f"仅 {','.join(s.value for s in expected)} 可流转到 {target.value}"
            )
        if target in (PurchaseReturnStatus.REJECTED, PurchaseReturnStatus.CANCELLED):
            action_label = "驳回" if target == PurchaseReturnStatus.REJECTED else "取消"
            self._assert_no_active_claims(return_id=order.id, action_label=action_label)
        order.status = target.value
        if record_audit:
            AuthService.record_audit(
                operator_id=operator_id,
                module="purchase",
                action=action,
                biz_id=order.id,
                detail={"return_no": order.return_no, **(audit_detail or {})},
            )
        return order

    def approve_return(self, *, return_id: int, operator_id: int | None = None) -> dict[str, Any]:
        order = self._transition(
            return_id=return_id,
            operator_id=operator_id,
            expected={PurchaseReturnStatus.PENDING_APPROVAL},
            target=PurchaseReturnStatus.APPROVED,
            action="return_approve",
        )
        order.approver_id = operator_id
        order.approved_at = _now()
        db.session.commit()
        return self.get_return(return_id=order.id)

    def reject_return(
        self, *, return_id: int, reason: str, operator_id: int | None = None
    ) -> dict[str, Any]:
        order = self._transition(
            return_id=return_id,
            operator_id=operator_id,
            expected={PurchaseReturnStatus.PENDING_APPROVAL},
            target=PurchaseReturnStatus.REJECTED,
            action="return_reject",
            audit_detail={"reason": reason},
        )
        order.status_remark = reason[:255]
        db.session.commit()
        return self.get_return(return_id=order.id)

    @transactional
    def ship_return(
        self,
        *,
        return_id: int,
        payload: PurchaseReturnShipSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        order = self._transition(
            return_id=return_id,
            operator_id=operator_id,
            expected={PurchaseReturnStatus.APPROVED},
            target=PurchaseReturnStatus.SHIPPED,
            action="return_ship",
            audit_detail={
                "logistics_company": payload.logistics_company,
                "tracking_no": payload.tracking_no,
            },
            record_audit=False,
        )
        items = db.session.scalars(
            select(PurchaseReturnItem)
            .where(
                PurchaseReturnItem.return_id == order.id,
                PurchaseReturnItem.deleted_at == DELETED_AT_ZERO,
            )
            # 固定按 batch_id 升序加行锁扣库，避免并发退供/报废涉及同批次时互相死锁。
            .order_by(PurchaseReturnItem.batch_id.asc(), PurchaseReturnItem.id.asc())
        ).all()
        try:
            outbound_batches: list[dict[str, Any]] = []
            for it in items:
                batch_info = self.inventory_service.return_to_supplier_outbound(
                    batch_id=int(it.batch_id),
                    qty=Decimal(it.stock_qty),
                    return_no=order.return_no,
                    ref_id=order.id,
                    reason=it.reason or payload.remark or "退供应商出库",
                    operator_id=operator_id,
                    commit=False,
                    record_audit=False,
                )
                outbound_batches.append(
                    {
                        "batch_id": int(it.batch_id),
                        "batch_no": str((batch_info or {}).get("batch_no") or ""),
                        "qty": str(Decimal(it.stock_qty)),
                        "reason": (it.reason or payload.remark or "退供应商出库")[:255],
                    }
                )
            AuthService.record_audit(
                operator_id=operator_id,
                module="purchase",
                action="return_ship",
                biz_id=order.id,
                detail={
                    "return_no": order.return_no,
                    "logistics_company": payload.logistics_company,
                    "tracking_no": payload.tracking_no,
                    "batches": outbound_batches,
                },
            )
            order.logistics_company = payload.logistics_company or ""
            order.tracking_no = payload.tracking_no or ""
            if payload.remark:
                # remark 列为 String(500)，追加前截断，避免多次出库备注把字段撑爆报 500。
                appended = f"{order.remark or ''}\n[出库备注] {payload.remark}".strip()
                order.remark = appended[:500]
            order.shipper_id = operator_id
            order.shipped_at = _now()
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return self.get_return(return_id=order.id)

    def receive_return(
        self,
        *,
        return_id: int,
        payload: PurchaseReturnReceiveSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        order = self._transition(
            return_id=return_id,
            operator_id=operator_id,
            expected={PurchaseReturnStatus.SHIPPED},
            target=PurchaseReturnStatus.RECEIVED,
            action="return_receive",
        )
        order.receiver_id = operator_id
        order.received_at = _now()
        order.receive_remark = payload.receive_remark or ""
        db.session.commit()
        return self.get_return(return_id=order.id)

    def close_return(self, *, return_id: int, operator_id: int | None = None) -> dict[str, Any]:
        order = self._transition(
            return_id=return_id,
            operator_id=operator_id,
            expected={PurchaseReturnStatus.RECEIVED},
            target=PurchaseReturnStatus.CLOSED,
            action="return_close",
        )
        order.closed_at = _now()
        db.session.commit()
        return self.get_return(return_id=order.id)

    def cancel_return(
        self, *, return_id: int, reason: str = "", operator_id: int | None = None
    ) -> dict[str, Any]:
        order = self._transition(
            return_id=return_id,
            operator_id=operator_id,
            expected={
                PurchaseReturnStatus.PENDING_APPROVAL,
                PurchaseReturnStatus.APPROVED,
            },
            target=PurchaseReturnStatus.CANCELLED,
            action="return_cancel",
            audit_detail={"reason": reason},
        )
        order.cancelled_at = _now()
        if reason:
            order.status_remark = reason[:255]
        db.session.commit()
        return self.get_return(return_id=order.id)

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def _enrich_returns(self, rows: list[PurchaseReturnOrder]) -> list[dict[str, Any]]:
        if not rows:
            return []
        supplier_ids = {r.supplier_id for r in rows}
        wh_ids = {r.warehouse_id for r in rows if r.warehouse_id}
        po_ids = {r.purchase_order_id for r in rows if r.purchase_order_id}
        supplier_map = {
            int(sid): str(name)
            for sid, name in db.session.execute(
                select(Supplier.id, Supplier.supplier_name).where(Supplier.id.in_(supplier_ids))
            ).all()
        } if supplier_ids else {}
        wh_map = {
            int(w.id): str(w.warehouse_name)
            for w in db.session.execute(
                select(Warehouse.id, Warehouse.warehouse_name).where(Warehouse.id.in_(wh_ids))
            ).all()
        } if wh_ids else {}
        po_map = {
            int(p.id): str(p.purchase_no)
            for p in db.session.execute(
                select(PurchaseOrder.id, PurchaseOrder.purchase_no).where(PurchaseOrder.id.in_(po_ids))
            ).all()
        } if po_ids else {}

        rid_ids = [r.id for r in rows]
        item_count: dict[int, int] = {}
        if rid_ids:
            for rid, cnt in db.session.execute(
                select(PurchaseReturnItem.return_id, func.count())
                .where(
                    PurchaseReturnItem.return_id.in_(rid_ids),
                    PurchaseReturnItem.deleted_at == DELETED_AT_ZERO,
                )
                .group_by(PurchaseReturnItem.return_id)
            ).all():
                item_count[int(rid)] = int(cnt)

        result = []
        for r in rows:
            d = r.to_dict()
            d["supplier_name"] = supplier_map.get(r.supplier_id, "")
            d["warehouse_name"] = wh_map.get(r.warehouse_id, "")
            d["purchase_no"] = po_map.get(r.purchase_order_id, "") if r.purchase_order_id else ""
            d["item_count"] = item_count.get(r.id, 0)
            result.append(d)
        return result

    def list_returns(
        self, *, query: PurchaseReturnQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(PurchaseReturnOrder).where(
            PurchaseReturnOrder.deleted_at == DELETED_AT_ZERO
        )
        if query.supplier_id is not None:
            stmt = stmt.where(PurchaseReturnOrder.supplier_id == query.supplier_id)
        if query.warehouse_id is not None:
            stmt = stmt.where(PurchaseReturnOrder.warehouse_id == query.warehouse_id)
        if query.status:
            stmt = stmt.where(PurchaseReturnOrder.status == query.status)
        if query.purchase_order_id is not None:
            stmt = stmt.where(PurchaseReturnOrder.purchase_order_id == query.purchase_order_id)
        if query.start_date:
            from datetime import datetime, time

            stmt = stmt.where(
                PurchaseReturnOrder.created_at >= datetime.combine(query.start_date, time.min)
            )
        if query.end_date:
            from datetime import datetime, time

            stmt = stmt.where(
                PurchaseReturnOrder.created_at <= datetime.combine(query.end_date, time.max)
            )
        if query.keyword:
            like = escape_like(query.keyword)
            po_sq = select(PurchaseOrder.id).where(
                PurchaseOrder.purchase_no.ilike(like, escape="\\"),
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
            )
            stmt = stmt.where(
                PurchaseReturnOrder.return_no.ilike(like, escape="\\")
                | PurchaseReturnOrder.tracking_no.ilike(like, escape="\\")
                | PurchaseReturnOrder.remark.ilike(like, escape="\\")
                | PurchaseReturnOrder.purchase_order_id.in_(po_sq)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(PurchaseReturnOrder.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        return self._enrich_returns(rows), total

    def get_return(self, *, return_id: int) -> dict[str, Any]:
        order = db.session.scalars(
            select(PurchaseReturnOrder).where(
                PurchaseReturnOrder.id == return_id,
                PurchaseReturnOrder.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if order is None:
            raise NotFoundError("采购退货单不存在")
        data = self._enrich_returns([order])[0]

        items = list(
            db.session.scalars(
                select(PurchaseReturnItem)
                .where(
                    PurchaseReturnItem.return_id == order.id,
                    PurchaseReturnItem.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(PurchaseReturnItem.id)
            ).all()
        )
        sku_ids = {i.sku_id for i in items}
        batch_ids = {i.batch_id for i in items}
        sku_meta: dict[int, tuple[str, str]] = {}
        if sku_ids:
            for sid, code, name in db.session.execute(
                select(ProductSku.id, ProductSku.sku_code, Product.product_name)
                .join(Product, Product.id == ProductSku.product_id)
                .where(ProductSku.id.in_(sku_ids))
            ).all():
                sku_meta[int(sid)] = (code or "", name or "")
        batch_no_map = {
            int(bid): str(no or "")
            for bid, no in db.session.execute(
                select(InventoryBatch.id, InventoryBatch.batch_no).where(
                    InventoryBatch.id.in_(batch_ids)
                )
            ).all()
        }
        enriched_items = []
        for it in items:
            d = it.to_dict()
            code, name = sku_meta.get(it.sku_id, ("", ""))
            d["sku_code"] = code
            d["product_name"] = name
            d["batch_no"] = batch_no_map.get(it.batch_id, "")
            enriched_items.append(d)
        data["items"] = enriched_items

        claims = list(
            db.session.scalars(
                select(SupplierClaim)
                .where(
                    SupplierClaim.purchase_return_id == order.id,
                    SupplierClaim.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(SupplierClaim.id)
            ).all()
        )
        data["claims"] = [self._claim_dict(c, with_settlements=False) for c in claims]
        return data

    # ------------------------------------------------------------------
    # 供应商索赔
    # ------------------------------------------------------------------

    def _claim_dict(self, claim: SupplierClaim, *, with_settlements: bool = True) -> dict[str, Any]:
        d = claim.to_dict()
        if with_settlements:
            rows = db.session.scalars(
                select(SupplierClaimSettlement)
                .where(SupplierClaimSettlement.claim_id == claim.id)
                .order_by(SupplierClaimSettlement.id)
            ).all()
            d["settlements"] = [s.to_dict() for s in rows]
        return d

    def _validate_claim_refs(
        self,
        *,
        supplier_id: int,
        return_id: int | None,
        po_id: int | None,
    ) -> None:
        return_po_id: int | None = None
        if return_id is not None:
            try:
                ret = self._get_return_locked(return_id=return_id)
            except NotFoundError as exc:
                raise NotFoundError(f"关联退货单 #{return_id} 不存在") from exc
            if int(ret.supplier_id) != int(supplier_id):
                raise BusinessError("退货单供应商与索赔供应商不一致")
            if ret.status in (
                PurchaseReturnStatus.CANCELLED.value,
                PurchaseReturnStatus.REJECTED.value,
            ):
                raise BusinessError(
                    f"关联退货单已{('取消' if ret.status == PurchaseReturnStatus.CANCELLED.value else '驳回')}，"
                    "不能作为索赔依据"
                )
            return_po_id = int(ret.purchase_order_id) if ret.purchase_order_id else None
        if po_id is not None:
            po = db.session.scalars(
                select(PurchaseOrder).where(
                    PurchaseOrder.id == po_id,
                    PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if po is None:
                raise NotFoundError(f"关联采购单 #{po_id} 不存在")
            if int(po.supplier_id) != int(supplier_id):
                raise BusinessError("采购单供应商与索赔供应商不一致")
            if int(po.status) == int(PurchaseStatus.CANCELLED):
                raise BusinessError("关联采购单已取消，不能作为索赔依据")
            if return_po_id is not None and return_po_id != int(po_id):
                raise BusinessError("关联退货单与采购单不是同一采购单")

    def create_claim(
        self,
        *,
        payload: SupplierClaimCreateSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        supplier = db.session.scalars(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if supplier is None:
            raise NotFoundError(f"供应商 #{payload.supplier_id} 不存在或已删除")
        self._validate_claim_refs(
            supplier_id=payload.supplier_id,
            return_id=payload.purchase_return_id,
            po_id=payload.purchase_order_id,
        )
        try:
            claim = SupplierClaim(
                claim_no=next_doc_no(prefix=DocPrefix.SUPPLIER_CLAIM.value),
                supplier_id=payload.supplier_id,
                purchase_return_id=payload.purchase_return_id,
                purchase_order_id=payload.purchase_order_id,
                claim_type=payload.claim_type.value,
                amount=Decimal(payload.amount).quantize(_Q2),
                settled_amount=Decimal("0.00"),
                status=SupplierClaimStatus.OPEN.value,
                reason=payload.reason or "",
                remark=payload.remark or "",
                operator_id=operator_id,
            )
            db.session.add(claim)
            db.session.flush()
            AuthService.record_audit(
                operator_id=operator_id,
                module="purchase",
                action="claim_create",
                biz_id=claim.id,
                detail={
                    "claim_no": claim.claim_no,
                    "supplier_id": claim.supplier_id,
                    "amount": str(claim.amount),
                    "claim_type": claim.claim_type,
                    "purchase_return_id": claim.purchase_return_id,
                    "purchase_order_id": claim.purchase_order_id,
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return self.get_claim(claim_id=claim.id)

    def list_claims(
        self, *, query: SupplierClaimQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(SupplierClaim).where(SupplierClaim.deleted_at == DELETED_AT_ZERO)
        if query.supplier_id is not None:
            stmt = stmt.where(SupplierClaim.supplier_id == query.supplier_id)
        if query.status is not None:
            stmt = stmt.where(SupplierClaim.status == query.status.value)
        if query.claim_type is not None:
            stmt = stmt.where(SupplierClaim.claim_type == query.claim_type.value)
        if query.purchase_return_id is not None:
            stmt = stmt.where(SupplierClaim.purchase_return_id == query.purchase_return_id)
        if query.purchase_order_id is not None:
            stmt = stmt.where(SupplierClaim.purchase_order_id == query.purchase_order_id)
        if query.start_date:
            from datetime import datetime, time

            stmt = stmt.where(
                SupplierClaim.created_at >= datetime.combine(query.start_date, time.min)
            )
        if query.end_date:
            from datetime import datetime, time

            stmt = stmt.where(
                SupplierClaim.created_at <= datetime.combine(query.end_date, time.max)
            )
        if query.keyword:
            like = escape_like(query.keyword)
            settle_sq = select(SupplierClaimSettlement.claim_id).where(
                SupplierClaimSettlement.ref_no.ilike(like, escape="\\")
            )
            stmt = stmt.where(
                SupplierClaim.claim_no.ilike(like, escape="\\")
                | SupplierClaim.reason.ilike(like, escape="\\")
                | SupplierClaim.id.in_(settle_sq)
            )
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(SupplierClaim.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )

        supplier_ids = {c.supplier_id for c in rows}
        supplier_map = {
            int(sid): str(name)
            for sid, name in db.session.execute(
                select(Supplier.id, Supplier.supplier_name).where(Supplier.id.in_(supplier_ids))
            ).all()
        } if supplier_ids else {}
        return_nos = {c.purchase_return_id for c in rows if c.purchase_return_id}
        po_ids = {c.purchase_order_id for c in rows if c.purchase_order_id}
        rn_map = {
            int(i): str(no)
            for i, no in db.session.execute(
                select(PurchaseReturnOrder.id, PurchaseReturnOrder.return_no).where(
                    PurchaseReturnOrder.id.in_(return_nos)
                )
            ).all()
        } if return_nos else {}
        po_map = {
            int(i): str(no)
            for i, no in db.session.execute(
                select(PurchaseOrder.id, PurchaseOrder.purchase_no).where(
                    PurchaseOrder.id.in_(po_ids)
                )
            ).all()
        } if po_ids else {}

        result = []
        for c in rows:
            d = self._claim_dict(c, with_settlements=False)
            d["supplier_name"] = supplier_map.get(c.supplier_id, "")
            d["return_no"] = rn_map.get(c.purchase_return_id, "") if c.purchase_return_id else ""
            d["purchase_no"] = po_map.get(c.purchase_order_id, "") if c.purchase_order_id else ""
            d["outstanding_amount"] = str(
                (Decimal(c.amount) - Decimal(c.settled_amount)).quantize(_Q2)
            )
            result.append(d)
        return result, total

    def get_claim(self, *, claim_id: int) -> dict[str, Any]:
        claim = db.session.scalars(
            select(SupplierClaim).where(
                SupplierClaim.id == claim_id,
                SupplierClaim.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if claim is None:
            raise NotFoundError("索赔单不存在")
        d = self._claim_dict(claim)
        supplier = db.session.scalar(
            select(Supplier.supplier_name).where(Supplier.id == claim.supplier_id)
        )
        d["supplier_name"] = str(supplier or "")
        if claim.purchase_return_id:
            rn = db.session.scalar(
                select(PurchaseReturnOrder.return_no).where(
                    PurchaseReturnOrder.id == claim.purchase_return_id
                )
            )
            d["return_no"] = str(rn or "")
        if claim.purchase_order_id:
            pno = db.session.scalar(
                select(PurchaseOrder.purchase_no).where(
                    PurchaseOrder.id == claim.purchase_order_id
                )
            )
            d["purchase_no"] = str(pno or "")
        d["outstanding_amount"] = str(
            (Decimal(claim.amount) - Decimal(claim.settled_amount)).quantize(_Q2)
        )
        return d

    def settle_claim(
        self,
        *,
        claim_id: int,
        payload: SupplierClaimSettleSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        conditions = (
            SupplierClaim.id == claim_id,
            SupplierClaim.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(SupplierClaim).where(*conditions)
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(SupplierClaim)
                .where(*conditions)
                .values(updated_at=SupplierClaim.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        claim = db.session.scalars(stmt).first()
        if claim is None:
            raise NotFoundError("索赔单不存在")
        if claim.status not in (
            SupplierClaimStatus.OPEN.value,
            SupplierClaimStatus.PARTIAL.value,
        ):
            raise BusinessError(f"索赔单当前状态「{claim.status}」不可核销")

        amount = Decimal(payload.amount).quantize(_Q2)
        outstanding = Decimal(claim.amount) - Decimal(claim.settled_amount)
        if amount > outstanding:
            raise BusinessError(
                f"本次核销 {amount} 超过未核销余额 {outstanding.quantize(_Q2)}"
            )

        # 核销幂等：显式键重试直接返回最新索赔；无键时用请求指纹短窗拦截双击/重试，
        # 避免在索赔余额充足时重复插入核销流水造成重复扣款。
        from app.services.idempotency_service import IdempotencyService

        explicit_key = IdempotencyService.resolve_explicit_key(
            getattr(payload, "idempotency_key", "") or ""
        )
        settle_fingerprint = {
            "claim_id": claim.id,
            "amount": str(amount),
            "method": payload.method.value,
            "ref_no": (payload.ref_no or "").strip(),
        }
        settle_request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="claim_settle",
            fingerprint_payload=settle_fingerprint,
        )
        if explicit_key:
            idem_key, existing_id, is_explicit = IdempotencyService.check_key(
                biz_type="claim_settle",
                explicit_key=explicit_key,
                conflict_label="索赔核销",
            )
            if existing_id is not None:
                if not IdempotencyService.fingerprint_matches(
                    biz_type="claim_settle",
                    effective_key=idem_key,
                    expected_fingerprint=settle_request_fingerprint,
                ):
                    raise ConflictError(
                        f"索赔核销幂等键「{idem_key}」已用于另一笔不同索赔或不同金额，已拦截重复提交"
                    )
                return self.get_claim(claim_id=claim.id)
        else:
            idem_key, _, is_explicit = IdempotencyService.check_key(
                biz_type="claim_settle",
                explicit_key="",
                fingerprint_payload=settle_fingerprint,
                conflict_label="索赔核销",
            )

        try:
            settlement = SupplierClaimSettlement(
                claim_id=claim.id,
                amount=amount,
                method=payload.method.value,
                ref_no=payload.ref_no or "",
                remark=payload.remark or "",
                operator_id=operator_id,
            )
            db.session.add(settlement)
            db.session.flush()
            IdempotencyService.record_key(
                biz_type="claim_settle",
                effective_key=idem_key,
                biz_id=settlement.id,
                is_explicit=is_explicit,
                conflict_label="索赔核销幂等键",
                request_fingerprint=settle_request_fingerprint,
            )
            new_settled = (Decimal(claim.settled_amount) + amount).quantize(_Q2)
            claim.settled_amount = new_settled
            if new_settled >= Decimal(claim.amount):
                claim.status = SupplierClaimStatus.SETTLED.value
                claim.settled_at = _now()
            else:
                claim.status = SupplierClaimStatus.PARTIAL.value

            AuthService.record_audit(
                operator_id=operator_id,
                module="purchase",
                action="claim_settle",
                biz_id=claim.id,
                detail={
                    "claim_no": claim.claim_no,
                    "amount": str(amount),
                    "method": payload.method.value,
                    "ref_no": payload.ref_no,
                    "settled_amount": str(new_settled),
                    "status": claim.status,
                },
            )
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        return self.get_claim(claim_id=claim.id)

    @transactional
    def cancel_claim(self, *, claim_id: int, operator_id: int | None = None) -> dict[str, Any]:
        conditions = (
            SupplierClaim.id == claim_id,
            SupplierClaim.deleted_at == DELETED_AT_ZERO,
        )
        stmt = select(SupplierClaim).where(*conditions)
        # 与 settle_claim 相同的加锁顺序/方言处理，防止核销与作废并发把已核销索赔覆写为 CANCELLED。
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(SupplierClaim)
                .where(*conditions)
                .values(updated_at=SupplierClaim.updated_at)
                .execution_options(synchronize_session=False)
            )
        else:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        claim = db.session.scalars(stmt).first()
        if claim is None:
            raise NotFoundError("索赔单不存在")
        if Decimal(claim.settled_amount or 0) > 0 or claim.status not in (
            SupplierClaimStatus.OPEN.value,
        ):
            raise BusinessError("已发生核销或非待核销状态的索赔单不能作废")
        claim.status = SupplierClaimStatus.CANCELLED.value
        AuthService.record_audit(
            operator_id=operator_id,
            module="purchase",
            action="claim_cancel",
            biz_id=claim.id,
            detail={"claim_no": claim.claim_no},
        )
        db.session.commit()
        return self.get_claim(claim_id=claim.id)
