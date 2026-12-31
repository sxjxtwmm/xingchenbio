"""Fulfillment full CRUD & state transition endpoints: deliveries, returns, samples."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.core.context import get_context, get_employee_id
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.response import ok, paginate
from app.models.base import _now_naive
from app.schemas.order import (
    DeliveryBatchCreateSchema,
    DeliveryCreateSchema,
    DeliveryQuerySchema,
    DeliveryTrackingUpdateSchema,
    SalesReturnCreateSchema,
    SalesReturnQuerySchema,
    SalesReturnStatusUpdateSchema,
    SampleOrderCreateSchema,
    SampleQuerySchema,
    SampleStatusUpdateSchema,
)
from app.services.logistics_service import LogisticsService
from app.services.order_service import OrderService

bp = Blueprint("fulfillment", __name__, url_prefix="/fulfillment")
_service = OrderService()
_logistics_service = LogisticsService()


# --- Deliveries ---


@bp.post("/deliveries")
@require_perm("fulfillment:ship")
@validate_body(DeliveryCreateSchema)
def ship_order():
    data = _service.ship_order(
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
        query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/deliveries/<int:delivery_id>")
@require_auth
def get_delivery(delivery_id: int):
    return ok(
        _service.get_delivery_detail(
            delivery_id=delivery_id,
            ctx=get_context(),
        )
    )


@bp.patch("/deliveries/<int:delivery_id>/sign")
@require_perm("fulfillment:ship")
def sign_delivery(delivery_id: int):
    data = _service.sign_delivery(
        delivery_id=delivery_id,
        ctx=get_context(),
    )
    return ok(data, message="发货单已签收")


@bp.patch("/deliveries/<int:delivery_id>/tracking")
@require_perm("fulfillment:ship")
@validate_body(DeliveryTrackingUpdateSchema)
def update_delivery_tracking(delivery_id: int):
    data = _service.update_delivery_tracking(
        delivery_id=delivery_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data, message="物流单号已更新")


# --- Logistics Routing & Webhooks ---


@bp.get("/logistics/deliveries/<int:delivery_id>/trace")
@require_auth
def get_delivery_logistics_trace(delivery_id: int):
    data = _logistics_service.get_trace_for_delivery(
        delivery_id=delivery_id,
        ctx=get_context(),
    )
    return ok(data)


@bp.post("/logistics/deliveries/<int:delivery_id>/refresh")
@require_auth
def refresh_delivery_logistics_trace(delivery_id: int):
    data = _logistics_service.refresh_trace_for_delivery(
        delivery_id=delivery_id,
        force=False,
        ctx=get_context(),
    )
    msg = (
        f"刚查询过物流路由，请 {data['cooldown_remaining_seconds']} 秒后再刷新"
        if data.get("cooldown_active")
        else "物流路由已更新"
    )
    return ok(data, message=msg)


@bp.post("/logistics/webhook/<provider>")
def logistics_webhook(provider: str):
    if request.form:
        payload = request.form.to_dict(flat=True)
    else:
        raw_json = request.get_json(silent=True)
        payload = raw_json if isinstance(raw_json, dict) else {}

    summary = _logistics_service.handle_webhook(provider=provider, payload_data=payload)
    normalized = (provider or "").strip().lower()
    if normalized == "kuaidi100":
        return (
            jsonify(
                {
                    "result": True,
                    "returnCode": "200",
                    "message": "接收成功",
                    "data": summary,
                }
            ),
            200,
        )
    if normalized == "kuaidiniao":
        return (
            jsonify(
                {
                    "EBusinessID": str(
                        current_app.config.get("LOGISTICS_CUSTOMER_CODE", "") or ""
                    ),
                    "UpdateTime": _now_naive().strftime("%Y-%m-%d %H:%M:%S"),
                    "Success": True,
                    "Reason": "",
                    "data": summary,
                }
            ),
            200,
        )
    return ok(summary, message="接收成功")


# --- Sales Returns ---


@bp.post("/returns")
@require_perm("fulfillment:return")
@validate_body(SalesReturnCreateSchema)
def create_sales_return():
    data = _service.create_sales_return(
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
        query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/returns/<int:return_id>")
@require_auth
def get_return(return_id: int):
    return ok(
        _service.get_return_detail(
            return_id=return_id,
            ctx=get_context(),
        )
    )


@bp.patch("/returns/<int:return_id>/status")
@require_perm("fulfillment:return")
@validate_body(SalesReturnStatusUpdateSchema)
def update_return_status(return_id: int):
    data = _service.update_return_status(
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
        query=query, ctx=get_context()
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/samples/<int:sample_id>")
@require_auth
def get_sample(sample_id: int):
    return ok(
        _service.get_sample_detail(
            sample_id=sample_id,
            ctx=get_context(),
        )
    )


@bp.patch("/samples/<int:sample_id>/status")
@require_perm("fulfillment:sample")
@validate_body(SampleStatusUpdateSchema)
def update_sample_status(sample_id: int):
    data = _service.update_sample_status(
        sample_id=sample_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data, message="打样单状态已更新")
