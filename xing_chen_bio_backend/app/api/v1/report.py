"""Management dashboard, SKU velocity, and Excel report export endpoints."""

from __future__ import annotations

from datetime import date
from io import BytesIO

from flask import Blueprint, request, send_file

from app.core.context import get_company_id, get_context
from app.core.decorators import require_any_perm, require_auth
from app.core.response import ok
from app.services.order_service import OrderService
from app.services.report_service import ReportService
from app.utils.date_util import today_business
from app.utils.excel_util import export_rows_to_excel_bytes, render_statement_excel

bp = Blueprint("report", __name__, url_prefix="/reports")
_report_service = ReportService()
_order_service = OrderService()


@bp.get("/dashboard")
@require_auth
def dashboard():
    start_raw = request.args.get("start_date")
    end_raw = request.args.get("end_date")
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    data = _report_service.get_dashboard_summary(
        company_id=get_company_id(),
        start_date=date.fromisoformat(start_raw) if start_raw else None,
        end_date=date.fromisoformat(end_raw) if end_raw else None,
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        ctx=get_context(),
    )
    return ok(data)


@bp.get("/sku-velocity")
@require_auth
def sku_velocity():
    start_raw = request.args.get("start_date")
    end_raw = request.args.get("end_date")
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    limit = request.args.get("limit", default=50, type=int)
    data = _report_service.get_sku_velocity(
        company_id=get_company_id(),
        start_date=date.fromisoformat(start_raw) if start_raw else None,
        end_date=date.fromisoformat(end_raw) if end_raw else None,
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        limit=min(max(limit, 1), 200),
        ctx=get_context(),
    )
    return ok(data)


@bp.get("/sales-performance/export")
@require_any_perm("report:read", "finance:read")
def export_sales_performance():
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    rows_data = _order_service.get_sales_performance(
        company_id=get_company_id(),
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        ctx=get_context(),
    )
    headers = ["销售ID", "销售姓名", "订单数", "总实付", "退款额", "净销售额", "商品成本", "物流成本", "毛利"]
    rows = [
        [
            r["employee_id"],
            r["employee_name"] or "未分配",
            r["order_count"],
            float(r["gross_amount"]),
            float(r["refund_amount"]),
            float(r["net_sales_amount"]),
            float(r["cost_amount"]),
            float(r["shipping_cost"]),
            float(r["gross_profit"]),
        ]
        for r in rows_data
    ]
    excel_bytes = export_rows_to_excel_bytes(headers, rows, sheet_title="销售净业绩")
    return send_file(
        BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="sales_performance.xlsx",
    )


@bp.get("/customers/<int:customer_id>/statement/export")
@require_any_perm("report:read", "finance:read", "customer:write")
def export_customer_statement(customer_id: int):
    period_label = request.args.get("period", today_business().strftime("%Y-%m"))
    customer_name, records = _report_service.build_customer_statement_rows(
        company_id=get_company_id(),
        customer_id=customer_id,
        ctx=get_context(),
    )
    excel_bytes = render_statement_excel(customer_name, period_label, records)
    return send_file(
        BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"statement_{customer_id}_{period_label}.xlsx",
    )
