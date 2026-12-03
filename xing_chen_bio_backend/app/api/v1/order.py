"""Order & Finance full CRUD and state transition endpoints."""

from __future__ import annotations

from datetime import date

from flask import Blueprint, g, request

from app.core.context import get_company_id, get_context, get_employee_id
from app.core.decorators import (
    require_any_perm,
    require_auth,
    require_perm,
    validate_body,
    validate_query,
)
from app.core.response import ok, paginate
from app.schemas.order import (
    BrushCostCreateSchema,
    BrushCostQuerySchema,
    OrderCreateSchema,
    OrderQuerySchema,
    OrderUpdateSchema,
    PaymentCreateSchema,
    PaymentQuerySchema,
    RefundCreateSchema,
    RefundQuerySchema,
    SalesAssignSchema,
)
from app.services.finance_service import FinanceService
from app.services.order_service import OrderService

bp = Blueprint("order", __name__, url_prefix="/orders")
_order_service = OrderService()
_finance_service = FinanceService()


# --- Sales Orders ---


@bp.post("")
@require_perm("order:write")
@validate_body(OrderCreateSchema)
def create_order():
    data = _order_service.create_order(
        company_id=get_company_id(),
        payload=g.body,
        operator_employee_id=get_employee_id(),
    )
    return ok(data, status_code=201)


@bp.get("")
@require_auth
@validate_query(OrderQuerySchema)
def list_orders():
    query: OrderQuerySchema = g.query
    items, total = _order_service.list_orders(
        company_id=get_company_id(),
        query=query,
        ctx=get_context(),
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/<int:order_id>")
@require_auth
def get_order(order_id: int):
    return ok(
        _order_service.get_order_detail(
            company_id=get_company_id(), order_id=order_id, ctx=get_context()
        )
    )


@bp.put("/<int:order_id>")
@require_perm("order:write")
@validate_body(OrderUpdateSchema)
def update_order(order_id: int):
    data = _order_service.update_order(
        company_id=get_company_id(),
        order_id=order_id,
        payload=g.body,
        ctx=get_context(),
    )
    return ok(data)


@bp.patch("/<int:order_id>/assign-sales")
@require_perm("order:assign")
@validate_body(SalesAssignSchema)
def assign_sales(order_id: int):
    body: SalesAssignSchema = g.body
    data = _order_service.assign_sales(
        company_id=get_company_id(),
        order_id=order_id,
        employee_id=body.employee_id,
        reason=body.reason,
        ctx=get_context(),
    )
    return ok(data)


@bp.patch("/<int:order_id>/finish")
@require_perm("order:write")
def finish_order(order_id: int):
    return ok(
        _order_service.finish_order(
            company_id=get_company_id(), order_id=order_id, ctx=get_context()
        ),
        message="订单已完结",
    )


@bp.patch("/<int:order_id>/cancel")
@require_perm("order:write")
def cancel_order(order_id: int):
    return ok(
        _order_service.cancel_order(
            company_id=get_company_id(), order_id=order_id, ctx=get_context()
        ),
        message="订单已取消",
    )


@bp.delete("/<int:order_id>")
@require_perm("order:write")
def delete_order(order_id: int):
    _order_service.delete_order(
        company_id=get_company_id(), order_id=order_id, ctx=get_context()
    )
    return ok(message="订单已删除")


@bp.get("/sales-performance")
@require_auth
def sales_performance():
    start_raw = request.args.get("start_date")
    end_raw = request.args.get("end_date")
    shop_id = request.args.get("shop_id", type=int)
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    data = _order_service.get_sales_performance(
        company_id=get_company_id(),
        start_date=date.fromisoformat(start_raw) if start_raw else None,
        end_date=date.fromisoformat(end_raw) if end_raw else None,
        shop_id=shop_id,
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        ctx=get_context(),
    )
    return ok(data)


# --- Payments ---


@bp.post("/payments")
@require_perm("finance:write")
@validate_body(PaymentCreateSchema)
def create_payment():
    data = _finance_service.record_payment(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.get("/payments")
@require_any_perm("finance:read", "finance:write")
@validate_query(PaymentQuerySchema)
def list_payments():
    query: PaymentQuerySchema = g.query
    items, total = _finance_service.list_payments(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


# --- Refunds ---


@bp.post("/refunds")
@require_perm("finance:write")
@validate_body(RefundCreateSchema)
def create_refund():
    data = _finance_service.record_refund(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.get("/refunds")
@require_any_perm("finance:read", "finance:write")
@validate_query(RefundQuerySchema)
def list_refunds():
    query: RefundQuerySchema = g.query
    items, total = _finance_service.list_refunds(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


# --- Brush Costs ---


@bp.post("/brush-costs")
@require_perm("finance:write")
@validate_body(BrushCostCreateSchema)
def create_brush_cost():
    data = _finance_service.record_brush_cost(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.get("/brush-costs")
@require_any_perm("finance:read", "finance:write")
@validate_query(BrushCostQuerySchema)
def list_brush_costs():
    query: BrushCostQuerySchema = g.query
    items, total = _finance_service.list_brush_costs(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.patch("/brush-costs/<int:cost_id>/settle")
@require_perm("finance:write")
def settle_brush_cost(cost_id: int):
    return ok(
        _finance_service.settle_brush_cost(company_id=get_company_id(), cost_id=cost_id),
        message="刷单费用已结算",
    )
