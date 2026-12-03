"""Purchase order full CRUD & warehouse receipt endpoints."""

from __future__ import annotations

from flask import Blueprint, g

from app.core.context import get_company_id, get_context, get_employee_id
from app.core.decorators import (
    require_any_perm,
    require_perm,
    validate_body,
    validate_query,
)
from app.core.response import ok, paginate
from app.schemas.purchase import (
    PurchaseOrderCreateSchema,
    PurchaseOrderQuerySchema,
    PurchaseOrderUpdateSchema,
    PurchaseReceiveSchema,
)
from app.services.purchase_service import PurchaseService

bp = Blueprint("purchase", __name__, url_prefix="/purchases")
_service = PurchaseService()


@bp.post("")
@require_perm("purchase:write")
@validate_body(PurchaseOrderCreateSchema)
def create_po():
    ctx = get_context()
    data = _service.create_purchase_order(
        company_id=get_company_id(),
        payload=g.body,
        employee_id=ctx.employee_id,
        username=ctx.username,
    )
    return ok(data, status_code=201)


@bp.get("")
@require_any_perm("purchase:read", "purchase:write", "purchase:receive")
@validate_query(PurchaseOrderQuerySchema)
def list_pos():
    query: PurchaseOrderQuerySchema = g.query
    items, total = _service.list_purchase_orders(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/<int:po_id>")
@require_any_perm("purchase:read", "purchase:write", "purchase:receive")
def get_po(po_id: int):
    return ok(_service.get_purchase_detail(company_id=get_company_id(), po_id=po_id))


@bp.put("/<int:po_id>")
@require_perm("purchase:write")
@validate_body(PurchaseOrderUpdateSchema)
def update_po(po_id: int):
    data = _service.update_purchase_order(
        company_id=get_company_id(), po_id=po_id, payload=g.body
    )
    return ok(data)


@bp.patch("/<int:po_id>/cancel")
@require_perm("purchase:write")
def cancel_po(po_id: int):
    return ok(_service.cancel_purchase_order(company_id=get_company_id(), po_id=po_id), message="采购单已取消")


@bp.delete("/<int:po_id>")
@require_perm("purchase:write")
def delete_po(po_id: int):
    _service.delete_purchase_order(company_id=get_company_id(), po_id=po_id)
    return ok(message="采购单已删除")


@bp.post("/<int:po_id>/receive")
@require_perm("purchase:receive")
@validate_body(PurchaseReceiveSchema)
def receive_po(po_id: int):
    data = _service.receive_purchase_order(
        company_id=get_company_id(),
        po_id=po_id,
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, message="采购入库成功")
