"""Inventory endpoints: batch inbound, FEFO deduction, lock/unlock, detail, summary, alerts, logs."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, g, request
from sqlalchemy import and_, func, or_, select

from app.core.constants import DELETED_AT_ZERO, DataScope, InventoryRefType
from app.core.context import RequestContext, get_context, get_employee_id
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.core.permissions import SUPPLIER_SOURCE_VIEW_PERMS
from app.core.response import ok, paginate
from app.extensions import db
from app.models.fulfillment import SalesReturnNote, SampleOrder
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.order import OrderInfo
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
from app.services.auth_service import AuthService
from app.services.inventory_service import InventoryService, is_quarantine_batch_no
from app.utils.date_util import today_business
from app.utils.query_util import escape_like

bp = Blueprint("inventory", __name__, url_prefix="/inventory")
_service = InventoryService()
_repo = InventoryRepository()

_INVENTORY_LOG_FULL_VIEW_PERMS: tuple[str, ...] = (
    "inventory:write",
    "fulfillment:ship",
    "finance:read",
    "report:read",
)


def _can_view_supplier(ctx: RequestContext) -> bool:
    return bool(
        ctx.is_super_admin
        or any(ctx.has_permission(p) for p in SUPPLIER_SOURCE_VIEW_PERMS)
    )


def _needs_inventory_log_scope_filter(ctx: RequestContext) -> bool:
    if ctx.is_super_admin or ctx.data_scope == DataScope.COMPANY.value:
        return False
    if ctx.data_scope not in (DataScope.SELF.value, DataScope.SHOP.value):
        return True
    return not any(ctx.has_permission(p) for p in _INVENTORY_LOG_FULL_VIEW_PERMS)


def _apply_inventory_log_scope(stmt: Any, ctx: RequestContext) -> Any:
    if not _needs_inventory_log_scope_filter(ctx):
        return stmt

    scoped_ref_types = (
        InventoryRefType.ORDER.value,
        InventoryRefType.RETURN.value,
        InventoryRefType.SAMPLE.value,
    )
    allowed_order_ids = AuthService.apply_data_scope_filter(
        select(OrderInfo.id).where(OrderInfo.deleted_at == DELETED_AT_ZERO),
        ctx=ctx,
        employee_col=OrderInfo.employee_id,
        shop_col=OrderInfo.shop_id,
    )
    if ctx.data_scope == DataScope.SHOP.value:
        allowed_return_ids = AuthService.apply_data_scope_filter(
            select(SalesReturnNote.id).where(SalesReturnNote.deleted_at == DELETED_AT_ZERO),
            ctx=ctx,
            shop_col=SalesReturnNote.shop_id,
        )
    else:
        allowed_return_ids = select(SalesReturnNote.id).where(
            SalesReturnNote.deleted_at == DELETED_AT_ZERO,
            SalesReturnNote.order_id.in_(allowed_order_ids),
        )
    allowed_sample_ids = AuthService.apply_data_scope_filter(
        select(SampleOrder.id).where(SampleOrder.deleted_at == DELETED_AT_ZERO),
        ctx=ctx,
        employee_col=SampleOrder.employee_id,
        shop_col=SampleOrder.shop_id,
    )
    return stmt.where(
        or_(
            InventoryLog.ref_type.is_(None),
            InventoryLog.ref_type.notin_(scoped_ref_types),
            and_(
                InventoryLog.ref_type == InventoryRefType.ORDER.value,
                InventoryLog.ref_id.in_(allowed_order_ids),
            ),
            and_(
                InventoryLog.ref_type == InventoryRefType.RETURN.value,
                InventoryLog.ref_id.in_(allowed_return_ids),
            ),
            and_(
                InventoryLog.ref_type == InventoryRefType.SAMPLE.value,
                InventoryLog.ref_id.in_(allowed_sample_ids),
            ),
        )
    )


def _mask_supplier_source(row: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """销售可查看底价(purchase_price)，但对无供应商来源权限的角色隐藏供应商及采购来源信息。"""
    if _can_view_supplier(ctx):
        return row
    masked = dict(row)
    has_purchase_source = (
        str(masked.get("inbound_type") or "").upper() == "CG"
        or masked.get("purchase_order_id") is not None
        or masked.get("supplier_id") is not None
    )
    masked["supplier_id"] = None
    masked["purchase_order_id"] = None
    masked["purchase_item_id"] = None
    if has_purchase_source:
        masked["inbound_no"] = ""
        masked["tracking_no"] = ""
    return masked


def _mask_inventory_log(row: dict[str, Any], ctx: RequestContext) -> dict[str, Any]:
    """库存流水对无供应商来源权限的销售隐藏采购/退供来源单号与备注，防止反查供应商。"""
    if _can_view_supplier(ctx):
        return row
    masked = dict(row)
    if str(masked.get("ref_type") or "") in (
        InventoryRefType.PURCHASE.value,
        InventoryRefType.PURCHASE_RETURN.value,
    ):
        masked["ref_id"] = None
        masked["inbound_no"] = ""
        masked["remark"] = ""
    return masked


@bp.get("/inbound-no/preview")
@require_auth
@validate_query(InboundNoPreviewQuerySchema)
def preview_inbound_no():
    q: InboundNoPreviewQuerySchema = g.query
    data = _service.preview_inbound_no(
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
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, status_code=201)


@bp.post("/inbound/batch")
@require_perm("inventory:write")
@validate_body(BatchInboundBatchSchema)
def batch_inbound_bulk():
    data = _service.inbound_batches_bulk(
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
        batch_id=body.batch_id,
        qty=body.qty,
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        operator_id=get_employee_id(),
        remark=body.remark,
        idempotency_key=body.idempotency_key,
    )
    return ok(data)


@bp.post("/unlock")
@require_perm("inventory:write")
@validate_body(BatchLockSchema)
def unlock_batch():
    body: BatchLockSchema = g.body
    data = _service.unlock_batch(
        batch_id=body.batch_id,
        qty=body.qty,
        ref_type=body.ref_type,
        ref_id=body.ref_id,
        operator_id=get_employee_id(),
        remark=body.remark,
        idempotency_key=body.idempotency_key,
    )
    return ok(data)


@bp.post("/scrap")
@require_perm("inventory:write")
@validate_body(BatchScrapSchema)
def scrap_batch():
    body: BatchScrapSchema = g.body
    data = _service.scrap_batch(
        batch_id=body.batch_id,
        qty=body.qty,
        reason=body.reason,
        from_locked=body.from_locked,
        operator_id=get_employee_id(),
        idempotency_key=body.idempotency_key,
    )
    return ok(data)


def _enrich_batch_flags(row: dict[str, Any], *, ref_today=None) -> dict[str, Any]:
    """Attach server-authoritative expiry & quarantine booleans (no browser clock/suffix guessing)."""
    today = ref_today or today_business()
    exp = row.get("expire_date")
    is_expired = False
    if exp is not None:
        if isinstance(exp, str):
            is_expired = exp < today.isoformat()
        else:
            is_expired = exp < today
    is_quarantined = is_quarantine_batch_no(row.get("batch_no"))
    enriched = dict(row)
    enriched["is_expired"] = is_expired
    enriched["is_quarantined"] = is_quarantined
    return enriched


@bp.get("/batches")
@require_auth
def list_batches():
    ctx = get_context()
    can_view_supplier = _can_view_supplier(ctx)
    warehouse_id = request.args.get("warehouse_id", type=int)
    sku_id = request.args.get("sku_id", type=int)
    supplier_id = request.args.get("supplier_id", type=int)
    if not can_view_supplier and supplier_id is not None:
        raise PermissionDeniedError("当前角色无权按供应商筛选库存批次")
    in_stock_only = request.args.get("in_stock_only", "").lower() in ("1", "true", "yes")
    keyword = (request.args.get("keyword") or "").strip()
    page = request.args.get("page", type=int)
    page_size = request.args.get("page_size", default=20, type=int)

    stmt = select(InventoryBatch).where(
        InventoryBatch.deleted_at == DELETED_AT_ZERO,
    )
    if warehouse_id is not None:
        stmt = stmt.where(InventoryBatch.warehouse_id == warehouse_id)
    if sku_id is not None:
        stmt = stmt.where(InventoryBatch.sku_id == sku_id)
    if supplier_id is not None:
        stmt = stmt.where(InventoryBatch.supplier_id == supplier_id)
    if in_stock_only:
        stmt = stmt.where(InventoryBatch.stock_qty > 0)
    if keyword:
        like = escape_like(keyword)
        if can_view_supplier:
            stmt = stmt.where(
                InventoryBatch.batch_no.ilike(like, escape="\\")
                | InventoryBatch.inbound_no.ilike(like, escape="\\")
                | InventoryBatch.goods_name.ilike(like, escape="\\")
            )
        else:
            stmt = stmt.where(
                InventoryBatch.batch_no.ilike(like, escape="\\")
                | InventoryBatch.goods_name.ilike(like, escape="\\")
            )

    today = today_business()
    if page is not None:
        safe_page = max(page, 1)
        safe_size = min(max(page_size or 20, 1), 200)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (safe_page - 1) * safe_size
        rows = db.session.scalars(
            stmt.order_by(InventoryBatch.id.desc()).offset(offset).limit(safe_size)
        ).all()
        items = [
            _mask_supplier_source(_enrich_batch_flags(r.to_dict(), ref_today=today), ctx)
            for r in rows
        ]
        return paginate(items, total=total, page=safe_page, page_size=safe_size)

    limit = request.args.get("limit", default=500, type=int)
    safe_limit = min(max(limit or 500, 1), 2000)
    rows = db.session.scalars(
        stmt.order_by(InventoryBatch.expire_date.asc(), InventoryBatch.id.asc()).limit(safe_limit)
    ).all()
    return ok(
        [
            _mask_supplier_source(_enrich_batch_flags(r.to_dict(), ref_today=today), ctx)
            for r in rows
        ]
    )


@bp.get("/batches/<int:batch_id>")
@require_auth
def get_batch_detail(batch_id: int):
    batch = _repo.get_by_id(batch_id, )
    if batch is None:
        raise NotFoundError("库存批次不存在")
    ctx = get_context()
    log_stmt = _apply_inventory_log_scope(
        select(InventoryLog).where(InventoryLog.batch_id == batch_id),
        ctx,
    )
    logs = db.session.scalars(
        log_stmt.order_by(InventoryLog.id.desc()).limit(50)
    ).all()
    data = _mask_supplier_source(_enrich_batch_flags(batch.to_dict()), ctx)
    data["logs"] = [_mask_inventory_log(log.to_dict(), ctx) for log in logs]
    return ok(data)


@bp.get("/summary")
@require_auth
def stock_summary():
    warehouse_id = request.args.get("warehouse_id", type=int)
    exclude_expired = request.args.get("exclude_expired", "").lower() in ("1", "true", "yes")
    data = _repo.sum_stock_by_sku(
        warehouse_id=warehouse_id,
        exclude_expired=exclude_expired,
    )
    return ok(data)


@bp.get("/expiry-alerts")
@require_auth
@validate_query(ExpiryAlertQuerySchema)
def expiry_alerts():
    query: ExpiryAlertQuerySchema = g.query
    data = _service.list_expiry_alerts(
        warning_days=query.warning_days,
        warehouse_id=query.warehouse_id,
    )
    ctx = get_context()
    return ok([_mask_supplier_source(_enrich_batch_flags(row), ctx) for row in data])


@bp.get("/logs")
@require_auth
def list_logs():
    warehouse_id = request.args.get("warehouse_id", type=int)
    sku_id = request.args.get("sku_id", type=int)
    batch_id = request.args.get("batch_id", type=int)
    log_type = request.args.get("type")
    page = request.args.get("page", type=int)
    page_size = request.args.get("page_size", default=20, type=int)
    stmt = select(InventoryLog).where()
    if warehouse_id is not None:
        stmt = stmt.where(InventoryLog.warehouse_id == warehouse_id)
    if sku_id is not None:
        stmt = stmt.where(InventoryLog.sku_id == sku_id)
    if batch_id is not None:
        stmt = stmt.where(InventoryLog.batch_id == batch_id)
    if log_type:
        stmt = stmt.where(InventoryLog.type == log_type)
    ctx = get_context()
    stmt = _apply_inventory_log_scope(stmt, ctx)
    if page is not None:
        safe_page = max(page, 1)
        safe_size = min(max(page_size or 20, 1), 200)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (safe_page - 1) * safe_size
        rows = db.session.scalars(
            stmt.order_by(InventoryLog.id.desc()).offset(offset).limit(safe_size)
        ).all()
        return paginate(
            [_mask_inventory_log(r.to_dict(), ctx) for r in rows],
            total=total,
            page=safe_page,
            page_size=safe_size,
        )
    rows = db.session.scalars(stmt.order_by(InventoryLog.id.desc()).limit(200)).all()
    return ok([_mask_inventory_log(r.to_dict(), ctx) for r in rows])
