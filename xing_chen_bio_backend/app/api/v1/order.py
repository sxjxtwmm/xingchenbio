"""Order & Finance full CRUD and state transition endpoints."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
import math

from flask import Blueprint, g, request, send_file

from app.core.context import get_context, get_employee_id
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
    MonthlyStatementGenerateSchema,
    MonthlyStatementQuerySchema,
    MonthlyStatementSettleSchema,
    OrderCreateSchema,
    OrderQuerySchema,
    OrderUpdateSchema,
    PaymentCreateSchema,
    PaymentQuerySchema,
    ReceivableAdjustmentSchema,
    RefundCreateSchema,
    RefundQuerySchema,
    RefundApproveSchema,
    RefundRejectSchema,
    SalesAssignSchema,
)
from app.services.finance_service import FinanceService
from app.services.order_service import OrderService
from app.utils.date_util import parse_iso_date, validate_date_range
from app.utils.excel_util import render_statement_excel

bp = Blueprint("order", __name__, url_prefix="/orders")
_order_service = OrderService()
_finance_service = FinanceService()


# --- Sales Orders ---


@bp.post("")
@require_perm("order:write")
@validate_body(OrderCreateSchema)
def create_order():
    data = _order_service.create_order(
        payload=g.body,
        operator_employee_id=get_employee_id(),
        ctx=get_context(),
    )
    return ok(data, status_code=201)


@bp.get("")
@require_auth
@validate_query(OrderQuerySchema)
def list_orders():
    query: OrderQuerySchema = g.query
    items, total = _order_service.list_orders(
        query=query,
        ctx=get_context(),
    )
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.get("/<int:order_id>")
@require_auth
def get_order(order_id: int):
    return ok(
        _order_service.get_order_detail(
            order_id=order_id, ctx=get_context()
        )
    )


@bp.put("/<int:order_id>")
@require_perm("order:write")
@validate_body(OrderUpdateSchema)
def update_order(order_id: int):
    data = _order_service.update_order(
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
            order_id=order_id, ctx=get_context()
        ),
        message="订单已完结",
    )


@bp.patch("/<int:order_id>/cancel")
@require_perm("order:write")
def cancel_order(order_id: int):
    return ok(
        _order_service.cancel_order(
            order_id=order_id, ctx=get_context()
        ),
        message="订单已取消",
    )


@bp.delete("/<int:order_id>")
@require_perm("order:write")
def delete_order(order_id: int):
    _order_service.delete_order(
        order_id=order_id, ctx=get_context()
    )
    return ok(message="订单已删除")


@bp.get("/sales-performance")
@require_auth
def sales_performance():
    start_d = parse_iso_date(request.args.get("start_date"), "start_date")
    end_d = parse_iso_date(request.args.get("end_date"), "end_date")
    validate_date_range(start_d, end_d, max_days=366)
    shop_id = request.args.get("shop_id", type=int)
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    data = _order_service.get_sales_performance(
        start_date=start_d,
        end_date=end_d,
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
    data = _finance_service.record_payment(payload=g.body, ctx=get_context())
    return ok(data, status_code=201)


@bp.get("/payments")
@require_any_perm("finance:read", "finance:write")
@validate_query(PaymentQuerySchema)
def list_payments():
    query: PaymentQuerySchema = g.query
    items, total = _finance_service.list_payments(query=query, ctx=get_context())
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


# --- Refunds ---


@bp.post("/refunds")
@require_perm("finance:write")
@validate_body(RefundCreateSchema)
def create_refund():
    data = _finance_service.record_refund(payload=g.body, ctx=get_context())
    return ok(data, status_code=201)


@bp.get("/refunds")
@require_any_perm("finance:read", "finance:write", "finance:approve")
@validate_query(RefundQuerySchema)
def list_refunds():
    query: RefundQuerySchema = g.query
    items, total = _finance_service.list_refunds(query=query, ctx=get_context())
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.post("/refunds/<int:refund_id>/approve")
@require_perm("finance:approve")
@validate_body(RefundApproveSchema)
def approve_refund(refund_id: int):
    data = _finance_service.approve_refund(
        refund_id=refund_id, ctx=get_context(), remark=g.body.remark
    )
    return ok(data)


@bp.post("/refunds/<int:refund_id>/reject")
@require_perm("finance:approve")
@validate_body(RefundRejectSchema)
def reject_refund(refund_id: int):
    data = _finance_service.reject_refund(
        refund_id=refund_id, ctx=get_context(), reason=g.body.reason
    )
    return ok(data)


@bp.post("/adjustments")
@require_perm("finance:write")
@validate_body(ReceivableAdjustmentSchema)
def create_receivable_adjustment():
    data = _finance_service.record_receivable_adjustment(
        payload=g.body, ctx=get_context()
    )
    return ok(data, status_code=201)


# --- Brush Costs ---


@bp.post("/brush-costs")
@require_perm("finance:write")
@validate_body(BrushCostCreateSchema)
def create_brush_cost():
    data = _finance_service.record_brush_cost(payload=g.body, ctx=get_context())
    return ok(data, status_code=201)


@bp.get("/brush-costs")
@require_any_perm("finance:read", "finance:write")
@validate_query(BrushCostQuerySchema)
def list_brush_costs():
    query: BrushCostQuerySchema = g.query
    items, total = _finance_service.list_brush_costs(query=query, ctx=get_context())
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.patch("/brush-costs/<int:cost_id>/settle")
@require_perm("finance:write")
def settle_brush_cost(cost_id: int):
    return ok(
        _finance_service.settle_brush_cost(cost_id=cost_id, ctx=get_context()),
        message="刷单费用已结算",
    )


# --- Monthly Statements (月结对账单与批量核销) ---


@bp.post("/statements/generate")
@require_perm("finance:write")
@validate_body(MonthlyStatementGenerateSchema)
def generate_monthly_statements():
    data = _finance_service.generate_monthly_statements(
        payload=g.body, ctx=get_context()
    )
    return ok(data, message=f"已生成 {data['count']} 张月结对账单", status_code=201)


@bp.get("/statements")
@require_any_perm("finance:read", "finance:write")
@validate_query(MonthlyStatementQuerySchema)
def list_monthly_statements():
    query: MonthlyStatementQuerySchema = g.query
    items, total, summary = _finance_service.list_monthly_statements(
        query=query, ctx=get_context()
    )
    return ok(
        {
            "items": items,
            "summary": summary,
            "pagination": {
                "page": query.page,
                "page_size": query.page_size,
                "total": total,
                "total_pages": math.ceil(total / query.page_size) if query.page_size else 0,
            },
        }
    )


@bp.get("/statements/<int:statement_id>")
@require_any_perm("finance:read", "finance:write")
def get_monthly_statement(statement_id: int):
    return ok(
        _finance_service.get_monthly_statement_detail(
            statement_id=statement_id, ctx=get_context()
        )
    )


@bp.patch("/statements/<int:statement_id>/confirm")
@require_perm("finance:write")
def confirm_monthly_statement(statement_id: int):
    return ok(
        _finance_service.confirm_monthly_statement(
            statement_id=statement_id, ctx=get_context()
        ),
        message="月结账单已确认",
    )


@bp.post("/statements/<int:statement_id>/settle")
@require_perm("finance:write")
@validate_body(MonthlyStatementSettleSchema)
def settle_monthly_statement(statement_id: int):
    data = _finance_service.settle_monthly_statement(
        statement_id=statement_id, payload=g.body, ctx=get_context()
    )
    return ok(data, message="月结收款已核销")


@bp.get("/statements/<int:statement_id>/export")
@require_any_perm("finance:read", "finance:write")
def export_monthly_statement(statement_id: int):
    detail = _finance_service.get_monthly_statement_detail(
        statement_id=statement_id, ctx=get_context()
    )
    records = [
        {
            "order_no": r["order_no"],
            "order_date": r["order_date"],
            "order_amount": Decimal(str(r["pay_amount"])),
            "refund_amount": Decimal(str(r["refund_amount"])),
            "receivable_amount": Decimal(str(r["receivable_amount"])),
            "paid_amount": Decimal(str(r["paid_amount"])),
            "unpaid_amount": Decimal(str(r["unpaid_amount"])),
            "remark": r["remark"],
        }
        for r in detail["orders"]
    ]
    excel_bytes = render_statement_excel(
        detail.get("customer_name") or f"客户#{detail['customer_id']}",
        detail["period"],
        records,
    )
    return send_file(
        BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"{detail['statement_no']}_{detail['period']}.xlsx",
    )
