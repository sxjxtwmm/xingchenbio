"""Purchase order full CRUD & warehouse receipt endpoints."""

from __future__ import annotations

from flask import Blueprint, g, request

from app.core.context import get_context, get_employee_id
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
    PurchaseReturnCreateSchema,
    PurchaseReturnQuerySchema,
    PurchaseReturnReceiveSchema,
    PurchaseReturnRejectSchema,
    PurchaseReturnShipSchema,
    SupplierClaimCreateSchema,
    SupplierClaimQuerySchema,
    SupplierClaimSettleSchema,
)
from app.services.purchase_return_service import PurchaseReturnService
from app.services.purchase_service import PurchaseService

bp = Blueprint("purchase", __name__, url_prefix="/purchases")
_service = PurchaseService()
_return_service = PurchaseReturnService()

_RETURN_VIEW_PERMS = (
    "purchase:read",
    "purchase:write",
    "purchase:receive",
    "purchase:return",
    "purchase:return_approve",
    "claim:read",
)
_CLAIM_VIEW_PERMS = (
    "claim:read",
    "claim:manage",
    "claim:settle",
    "finance:read",
)


@bp.post("")
@require_perm("purchase:write")
@validate_body(PurchaseOrderCreateSchema)
def create_po():
    ctx = get_context()
    data = _service.create_purchase_order(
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
    items, total, summary = _service.list_purchase_orders(query=query)
    total_pages = (total + query.page_size - 1) // query.page_size if query.page_size > 0 else 0
    return ok(
        {
            "items": items,
            "summary": summary,
            "pagination": {
                "total": total,
                "page": query.page,
                "page_size": query.page_size,
                "total_pages": total_pages,
            },
        }
    )


@bp.get("/<int:po_id>")
@require_any_perm("purchase:read", "purchase:write", "purchase:receive")
def get_po(po_id: int):
    return ok(_service.get_purchase_detail(po_id=po_id))


@bp.put("/<int:po_id>")
@require_perm("purchase:write")
@validate_body(PurchaseOrderUpdateSchema)
def update_po(po_id: int):
    data = _service.update_purchase_order(
        po_id=po_id, payload=g.body
    )
    return ok(data)


@bp.patch("/<int:po_id>/cancel")
@require_perm("purchase:write")
def cancel_po(po_id: int):
    return ok(_service.cancel_purchase_order(po_id=po_id), message="采购单已取消")


@bp.delete("/<int:po_id>")
@require_perm("purchase:write")
def delete_po(po_id: int):
    _service.delete_purchase_order(po_id=po_id)
    return ok(message="采购单已删除")


@bp.post("/<int:po_id>/receive")
@require_perm("purchase:receive")
@validate_body(PurchaseReceiveSchema)
def receive_po(po_id: int):
    data = _service.receive_purchase_order(
        po_id=po_id,
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, message="采购入库成功")


# ---------------------------------------------------------------------------
# 退供应商
# ---------------------------------------------------------------------------


@bp.post("/returns")
@require_perm("purchase:return")
@validate_body(PurchaseReturnCreateSchema)
def create_purchase_return():
    data = _return_service.create_return(
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, status_code=201, message="退货单已创建，待审批")


@bp.get("/returns")
@require_any_perm(*_RETURN_VIEW_PERMS)
@validate_query(PurchaseReturnQuerySchema)
def list_purchase_returns():
    query: PurchaseReturnQuerySchema = g.query
    items, total = _return_service.list_returns(query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/returns/<int:return_id>")
@require_any_perm(*_RETURN_VIEW_PERMS)
def get_purchase_return(return_id: int):
    return ok(_return_service.get_return(return_id=return_id))


@bp.post("/returns/<int:return_id>/approve")
@require_perm("purchase:return_approve")
def approve_purchase_return(return_id: int):
    return ok(
        _return_service.approve_return(
            return_id=return_id, operator_id=get_employee_id()
        ),
        message="退货单已批准",
    )


@bp.post("/returns/<int:return_id>/reject")
@require_perm("purchase:return_approve")
@validate_body(PurchaseReturnRejectSchema)
def reject_purchase_return(return_id: int):
    return ok(
        _return_service.reject_return(
            return_id=return_id,
            reason=g.body.reason,
            operator_id=get_employee_id(),
        ),
        message="退货单已驳回",
    )


@bp.post("/returns/<int:return_id>/ship")
@require_perm("purchase:return")
@validate_body(PurchaseReturnShipSchema)
def ship_purchase_return(return_id: int):
    return ok(
        _return_service.ship_return(
            return_id=return_id,
            payload=g.body,
            operator_id=get_employee_id(),
        ),
        message="已出库退供",
    )


@bp.post("/returns/<int:return_id>/receive")
@require_perm("purchase:return")
@validate_body(PurchaseReturnReceiveSchema)
def receive_purchase_return(return_id: int):
    return ok(
        _return_service.receive_return(
            return_id=return_id,
            payload=g.body,
            operator_id=get_employee_id(),
        ),
        message="供应商已签收",
    )


@bp.post("/returns/<int:return_id>/close")
@require_perm("purchase:return_approve")
def close_purchase_return(return_id: int):
    return ok(
        _return_service.close_return(
            return_id=return_id, operator_id=get_employee_id()
        ),
        message="退货单已结案",
    )


@bp.post("/returns/<int:return_id>/cancel")
@require_perm("purchase:return")
def cancel_purchase_return(return_id: int):
    body = request.get_json(silent=True)
    reason = ""
    if isinstance(body, dict):
        reason = str(body.get("reason") or "").strip()[:255]
    return ok(
        _return_service.cancel_return(
            return_id=return_id,
            reason=reason,
            operator_id=get_employee_id(),
        ),
        message="退货单已取消",
    )


# ---------------------------------------------------------------------------
# 供应商索赔 / 扣款
# ---------------------------------------------------------------------------


@bp.post("/claims")
@require_perm("claim:manage")
@validate_body(SupplierClaimCreateSchema)
def create_supplier_claim():
    data = _return_service.create_claim(
        payload=g.body,
        operator_id=get_employee_id(),
    )
    return ok(data, status_code=201, message="索赔单已登记")


@bp.get("/claims")
@require_any_perm(*_CLAIM_VIEW_PERMS)
@validate_query(SupplierClaimQuerySchema)
def list_supplier_claims():
    query: SupplierClaimQuerySchema = g.query
    items, total = _return_service.list_claims(query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/claims/<int:claim_id>")
@require_any_perm(*_CLAIM_VIEW_PERMS)
def get_supplier_claim(claim_id: int):
    return ok(_return_service.get_claim(claim_id=claim_id))


@bp.post("/claims/<int:claim_id>/settle")
@require_perm("claim:settle")
@validate_body(SupplierClaimSettleSchema)
def settle_supplier_claim(claim_id: int):
    return ok(
        _return_service.settle_claim(
            claim_id=claim_id,
            payload=g.body,
            operator_id=get_employee_id(),
        ),
        message="核销成功",
    )


@bp.post("/claims/<int:claim_id>/cancel")
@require_perm("claim:manage")
def cancel_supplier_claim(claim_id: int):
    return ok(
        _return_service.cancel_claim(
            claim_id=claim_id, operator_id=get_employee_id()
        ),
        message="索赔单已作废",
    )
