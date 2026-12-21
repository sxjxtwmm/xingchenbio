"""Inventory endpoints: batch inbound, FEFO deduction, lock/unlock, detail, summary, alerts, logs."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, g, request
from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO
from app.core.context import RequestContext, get_company_id, get_context, get_employee_id
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.exceptions import NotFoundError
from app.core.response import ok
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryLog
from app.repositories.inventory_repo import InventoryRepository
from app.schemas.inventory import (
    BatchInboundBatchSchema,
    BatchInboundSchema,
    BatchLockSchema,
    BatchScrapSchema,
    ExpiryAlertQuerySchema,
    FefoDeductSchema,
    InboundNoNextSchema,
    InboundNoPreviewQuerySchema,
)
from app.services.inventory_service import InventoryService

bp = Blueprint("inventory", __name__, url_prefix="/inventory")
_service = InventoryService()
_repo = InventoryRepository()

_SUPPLIER_SOURCE_PERMS = (
    "supplier:read",
    "supplier:write",
    "purchase:read",
    "purchase:write",
    "purchase:receive",
    "inventory:write",
    "finance:read",
    "finance:write",
)


def _mask_supplier_source(row: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """销售人员可查看底价(purchase_price)，但对无供应商/采购权限角色隐藏供应商及采购来源 ID。"""
    if ctx.is_super_admin or any(ctx.has_permission(p) for p in _SUPPLIER_SOURCE_PERMS):
        return row
    masked = dict(row)
    masked["supplier_id"] = None
    masked["purchase_order_id"] = None
    masked["purchase_item_id"] = None
    return masked


@bp.get("/inbound-no/preview")
@require_auth
@validate_query(InboundNoPreviewQuerySchema)
def preview_inbound_no():
    q: InboundNoPreviewQuerySchema = g.query
    data = _service.preview_inbound_no(
        company_id=get_company_id(),
        inbound_type=q.inbound_type,
        warehouse_id=q.warehouse_id,
        biz_date=q.biz_date,
    )
    return ok(data)


@bp.post("/inbound-no/next")
@require_perm("inventory:write")
@validate_body(InboundNoNextSchema)
def next_inbound_no():
    body: InboundNoNextSchema = g.body
    inbound_no = _service.next_inbound_no(
        company_id=get_company_id(),
        inbound_type=body.inbound_type,
        warehouse_id=body.warehouse_id,
        biz_date=body.biz_date,
        commit=True,
    )
    return ok({"inbound_no": inbound_no}, status_code=201)


@bp.post("/inbound")
@require_perm("inventory:write")
@validate_body(BatchInboundSchema)
def batch_inbound():
    data = _service.inbound_batch(
        company_id=get_company_id(),
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, status_code=201)


@bp.post("/inbound/batch")
@require_perm("inventory:write")
@validate_body(BatchInboundBatchSchema)
def batch_inbound_bulk():
    data = _service.inbound_batches_bulk(
        company_id=get_company_id(),
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, message="批量入库成功", status_code=201)


@bp.post("/fefo-deduct")
@require_perm("inventory:write")
@validate_body(FefoDeductSchema)
def fefo_deduct():
    body: FefoDeductSchema = g.body
    slices = _service.deduct_fefo(
        company_id=get_company_id(),
        warehouse_id=body.warehouse_id,
        sku_id=body.sku_id,
        qty=body.qty,
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        operator_id=get_employee_id(),
        remark=body.remark,
        idempotency_key=body.idempotency_key,
    )
    return ok(
        [
            {
                "batch_id": s.batch_id,
                "batch_no": s.batch_no,
                "qty": s.qty,
                "cost_price": s.cost_price,
                "expire_date": s.expire_date,
            }
            for s in slices
        ]
    )


@bp.post("/lock")
@require_perm("inventory:write")
@validate_body(BatchLockSchema)
def lock_batch():
    body: BatchLockSchema = g.body
    data = _service.lock_batch(
        company_id=get_company_id(),
        batch_id=body.batch_id,
        qty=body.qty,
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        operator_id=get_employee_id(),
        remark=body.remark,
    )
    return ok(data)


@bp.post("/unlock")
@require_perm("inventory:write")
@validate_body(BatchLockSchema)
def unlock_batch():
    body: BatchLockSchema = g.body
    data = _service.unlock_batch(
        company_id=get_company_id(),
        batch_id=body.batch_id,
        qty=body.qty,
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        operator_id=get_employee_id(),
        remark=body.remark,
    )
    return ok(data)


@bp.post("/scrap")
@require_perm("inventory:write")
@validate_body(BatchScrapSchema)
def scrap_batch():
    body: BatchScrapSchema = g.body
    data = _service.scrap_batch(
        company_id=get_company_id(),
        batch_id=body.batch_id,
        qty=body.qty,
        reason=body.reason,
        from_locked=body.from_locked,
        operator_id=get_employee_id(),
    )
    return ok(data)


@bp.get("/batches")
@require_auth
def list_batches():
    warehouse_id = request.args.get("warehouse_id", type=int)
    sku_id = request.args.get("sku_id", type=int)
    limit = request.args.get("limit", default=500, type=int)
    safe_limit = min(max(limit or 500, 1), 2000)
    stmt = select(InventoryBatch).where(
        InventoryBatch.company_id == get_company_id(),
        InventoryBatch.deleted_at == DELETED_AT_ZERO,
    )
    if warehouse_id is not None:
        stmt = stmt.where(InventoryBatch.warehouse_id == warehouse_id)
    if sku_id is not None:
        stmt = stmt.where(InventoryBatch.sku_id == sku_id)
    rows = db.session.scalars(
        stmt.order_by(InventoryBatch.expire_date.asc(), InventoryBatch.id.asc()).limit(safe_limit)
    ).all()
    ctx = get_context()
    return ok([_mask_supplier_source(r.to_dict(), ctx) for r in rows])


@bp.get("/batches/<int:batch_id>")
@require_auth
def get_batch_detail(batch_id: int):
    cid = get_company_id()
    batch = _repo.get_by_id(batch_id, company_id=cid)
    if batch is None:
        raise NotFoundError("库存批次不存在")
    logs = db.session.scalars(
        select(InventoryLog)
        .where(InventoryLog.company_id == cid, InventoryLog.batch_id == batch_id)
        .order_by(InventoryLog.id.desc())
        .limit(50)
    ).all()
    data = _mask_supplier_source(batch.to_dict(), get_context())
    data["logs"] = [log.to_dict() for log in logs]
    return ok(data)


@bp.get("/summary")
@require_auth
def stock_summary():
    warehouse_id = request.args.get("warehouse_id", type=int)
    data = _repo.sum_stock_by_sku(company_id=get_company_id(), warehouse_id=warehouse_id)
    return ok(data)


@bp.get("/expiry-alerts")
@require_auth
@validate_query(ExpiryAlertQuerySchema)
def expiry_alerts():
    query: ExpiryAlertQuerySchema = g.query
    data = _service.list_expiry_alerts(
        company_id=get_company_id(),
        warning_days=query.warning_days,
        warehouse_id=query.warehouse_id,
    )
    ctx = get_context()
    return ok([_mask_supplier_source(row, ctx) for row in data])


@bp.get("/logs")
@require_auth
def list_logs():
    sku_id = request.args.get("sku_id", type=int)
    batch_id = request.args.get("batch_id", type=int)
    log_type = request.args.get("type")
    stmt = select(InventoryLog).where(InventoryLog.company_id == get_company_id())
    if sku_id is not None:
        stmt = stmt.where(InventoryLog.sku_id == sku_id)
    if batch_id is not None:
        stmt = stmt.where(InventoryLog.batch_id == batch_id)
    if log_type:
        stmt = stmt.where(InventoryLog.type == log_type)
    rows = db.session.scalars(stmt.order_by(InventoryLog.id.desc()).limit(200)).all()
    return ok([r.to_dict() for r in rows])
