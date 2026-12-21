"""Fulfillment full CRUD & state transition endpoints: deliveries, returns, samples."""

from __future__ import annotations

from flask import Blueprint, g

from app.core.context import get_company_id, get_context, get_employee_id
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.response import ok, paginate
from app.schemas.order import (
    DeliveryBatchCreateSchema,
    DeliveryCreateSchema,
    DeliveryQuerySchema,
    SalesReturnCreateSchema,
    SalesReturnQuerySchema,
    SalesReturnStatusUpdateSchema,
    SampleOrderCreateSchema,
    SampleQuerySchema,
    SampleStatusUpdateSchema,
)
from app.services.order_service import OrderService

bp = Blueprint("fulfillment", __name__, url_prefix="/fulfillment")
_service = OrderService()


# --- Deliveries ---


@bp.post("/deliveries")
@require_perm("fulfillment:ship")
@validate_body(DeliveryCreateSchema)
def ship_order():
    data = _service.ship_order(
        company_id=get_company_id(),
        payload=g.body,
        operator_id=get_employee_id(),
        ctx=get_context(),
    )
    return ok(data, message="发货成功", status_code=201)


@bp.post("/deliveries/batch")
@require_perm("fulfillment:ship")
@validate_body(DeliveryBatchCreateSchema)
def ship_order_batch():
    data = _service.ship_order_batch(
        company_id=get_company_id(),
        payload=g.body,
        operator_id=get_employee_id(),
        ctx=get_context(),
    )
    return ok(data, message="拆包发货成功", status_code=201)


@bp.get("/deliveries")
@require_auth
@validate_query(DeliveryQuerySchema)
def list_deliveries():
    query: DeliveryQuerySchema = g.query
    items, total = _service.list_deliveries(
        company_id=get_company_id(), query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/deliveries/<int:delivery_id>")
@require_auth
def get_delivery(delivery_id: int):
    return ok(
        _service.get_delivery_detail(
            company_id=get_company_id(),
            delivery_id=delivery_id,
            ctx=get_context(),
        )
    )


@bp.patch("/deliveries/<int:delivery_id>/sign")
@require_perm("fulfillment:ship")
def sign_delivery(delivery_id: int):
    data = _service.sign_delivery(
        company_id=get_company_id(),
        delivery_id=delivery_id,
        ctx=get_context(),
    )
    return ok(data, message="发货单已签收")


# --- Sales Returns ---


@bp.post("/returns")
@require_perm("fulfillment:return")
@validate_body(SalesReturnCreateSchema)
def create_sales_return():
    data = _service.create_sales_return(
        company_id=get_company_id(),
        payload=g.body,
        operator_id=get_employee_id(),
        ctx=get_context(),
    )
    msg = "退货入库完成" if data.get("status") in {"STORED", "REFUNDED"} else "退货申请已提交"
    return ok(data, message=msg, status_code=201)


@bp.get("/returns")
@require_auth
@validate_query(SalesReturnQuerySchema)
def list_returns():
    query: SalesReturnQuerySchema = g.query
    items, total = _service.list_returns(
        company_id=get_company_id(), query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/returns/<int:return_id>")
@require_auth
def get_return(return_id: int):
    return ok(
        _service.get_return_detail(
            company_id=get_company_id(),
            return_id=return_id,
            ctx=get_context(),
        )
    )


@bp.patch("/returns/<int:return_id>/status")
@require_perm("fulfillment:return")
@validate_body(SalesReturnStatusUpdateSchema)
def update_return_status(return_id: int):
    data = _service.update_return_status(
        company_id=get_company_id(),
        return_id=return_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data, message="退货单状态已更新")


# --- Samples ---


@bp.post("/samples")
@require_perm("fulfillment:sample")
@validate_body(SampleOrderCreateSchema)
def create_sample():
    data = _service.create_sample_order(
        company_id=get_company_id(),
        payload=g.body,
        operator_employee_id=get_employee_id(),
        ctx=get_context(),
    )
    return ok(data, status_code=201)


@bp.get("/samples")
@require_auth
@validate_query(SampleQuerySchema)
def list_samples():
    query: SampleQuerySchema = g.query
    items, total = _service.list_samples(
        company_id=get_company_id(), query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/samples/<int:sample_id>")
@require_auth
def get_sample(sample_id: int):
    return ok(
        _service.get_sample_detail(
            company_id=get_company_id(),
            sample_id=sample_id,
            ctx=get_context(),
        )
    )


@bp.patch("/samples/<int:sample_id>/status")
@require_perm("fulfillment:sample")
@validate_body(SampleStatusUpdateSchema)
def update_sample_status(sample_id: int):
    data = _service.update_sample_status(
        company_id=get_company_id(),
        sample_id=sample_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data, message="打样单状态已更新")
