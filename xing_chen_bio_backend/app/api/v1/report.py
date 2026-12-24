"""Management dashboard, SKU velocity, and Excel report export endpoints."""

from __future__ import annotations

from io import BytesIO
import re

from flask import Blueprint, request, send_file

from app.core.constants import OrderItemType
from app.core.context import get_context
from app.core.decorators import require_any_perm, require_auth
from app.core.exceptions import ValidationError
from app.core.response import ok
from app.services.order_service import OrderService
from app.services.report_service import ReportService
from app.utils.date_util import natural_month_bounds, parse_iso_date, validate_date_range
from app.utils.excel_util import export_rows_to_excel_bytes, render_statement_excel

bp = Blueprint("report", __name__, url_prefix="/reports")

# 报表同步查询/导出的最大日期跨度（含端点），防止一次扫多年历史拖垮数据库
_REPORT_MAX_RANGE_DAYS = 366
_report_service = ReportService()
_order_service = OrderService()


@bp.get("/dashboard")
@require_auth
def dashboard():
    start_d = parse_iso_date(request.args.get("start_date"), "start_date")
    end_d = parse_iso_date(request.args.get("end_date"), "end_date")
    validate_date_range(start_d, end_d, max_days=_REPORT_MAX_RANGE_DAYS)
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    data = _report_service.get_dashboard_summary(
        start_date=start_d,
        end_date=end_d,
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        ctx=get_context(),
    )
    return ok(data)


@bp.get("/sku-velocity")
@require_auth
def sku_velocity():
    start_d = parse_iso_date(request.args.get("start_date"), "start_date")
    end_d = parse_iso_date(request.args.get("end_date"), "end_date")
    validate_date_range(start_d, end_d, max_days=_REPORT_MAX_RANGE_DAYS)
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    limit = request.args.get("limit", default=50, type=int)
    data = _report_service.get_sku_velocity(
        start_date=start_d,
        end_date=end_d,
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        limit=min(max(limit, 1), 200),
        ctx=get_context(),
    )
    return ok(data)


@bp.get("/sales-performance/export")
@require_any_perm("report:read", "finance:read")
def export_sales_performance():
    from decimal import Decimal

    start_d = parse_iso_date(request.args.get("start_date"), "start_date")
    end_d = parse_iso_date(request.args.get("end_date"), "end_date")
    validate_date_range(start_d, end_d, max_days=_REPORT_MAX_RANGE_DAYS)
    entity_id = request.args.get("entity_id", type=int)
    taxpayer_type = request.args.get("taxpayer_type") or None
    rows_data = _order_service.get_sales_performance(
        start_date=start_d,
        end_date=end_d,
        entity_id=entity_id,
        taxpayer_type=taxpayer_type,
        ctx=get_context(),
    )
    headers = ["销售ID", "销售姓名", "订单数", "总实付", "退款额", "净销售额", "商品成本", "物流成本", "毛利"]
    rows = []
    tot_orders = 0
    tot_gross = Decimal("0.00")
    tot_refund = Decimal("0.00")
    tot_net = Decimal("0.00")
    tot_cost = Decimal("0.00")
    tot_ship = Decimal("0.00")
    tot_gp = Decimal("0.00")
    for r in rows_data:
        oc = int(r["order_count"] or 0)
        g_amt = Decimal(str(r["gross_amount"]))
        ref_amt = Decimal(str(r["refund_amount"]))
        net_amt = Decimal(str(r["net_sales_amount"]))
        cost_amt = Decimal(str(r["cost_amount"]))
        ship_amt = Decimal(str(r["shipping_cost"]))
        gp_amt = Decimal(str(r["gross_profit"]))
        tot_orders += oc
        tot_gross += g_amt
        tot_refund += ref_amt
        tot_net += net_amt
        tot_cost += cost_amt
        tot_ship += ship_amt
        tot_gp += gp_amt
        rows.append(
            [
                r["employee_id"],
                r["employee_name"] or "未分配",
                oc,
                float(g_amt),
                float(ref_amt),
                float(net_amt),
                float(cost_amt),
                float(ship_amt),
                float(gp_amt),
            ]
        )
    summary_row = [
        "合计",
        f"共 {len(rows_data)} 人",
        tot_orders,
        float(tot_gross),
        float(tot_refund),
        float(tot_net),
        float(tot_cost),
        float(tot_ship),
        float(tot_gp),
    ]
    excel_bytes = export_rows_to_excel_bytes(
        headers,
        rows,
        sheet_title="销售净业绩",
        money_cols=(4, 5, 6, 7, 8, 9),
        summary_row=summary_row,
    )
    return send_file(
        BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="sales_performance.xlsx",
    )


@bp.get("/customers/<int:customer_id>/statement/export")
@require_any_perm("report:read", "finance:read", "customer:write")
def export_customer_statement(customer_id: int):
    raw_period = (request.args.get("period") or "").strip()
    is_all = not raw_period or raw_period.upper() == "ALL"
    if not is_all:
        try:
            natural_month_bounds(raw_period)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
    period_label = "全部历史" if is_all else raw_period
    file_suffix = "ALL" if is_all else re.sub(r"[^0-9A-Za-z_-]+", "_", raw_period)
    customer_name, records = _report_service.build_customer_statement_rows(
        customer_id=customer_id,
        period=None if is_all else raw_period,
        ctx=get_context(),
    )
    excel_bytes = render_statement_excel(customer_name, period_label, records)
    return send_file(
        BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=f"statement_{customer_id}_{file_suffix}.xlsx",
    )


_GIFT_LINE_TYPES = {
    OrderItemType.GIFT.value,
    OrderItemType.SAMPLE.value,
    OrderItemType.COMP.value,
}


def _parse_gift_filters():
    start_d = parse_iso_date(request.args.get("start_date"), "start_date")
    end_d = parse_iso_date(request.args.get("end_date"), "end_date")
    validate_date_range(start_d, end_d, max_days=_REPORT_MAX_RANGE_DAYS)
    line_type = (request.args.get("line_type") or "").strip().upper() or None
    if line_type is not None and line_type not in _GIFT_LINE_TYPES:
        raise ValidationError("line_type 仅支持 GIFT / SAMPLE / COMP")
    return {
        "start_date": start_d,
        "end_date": end_d,
        "entity_id": request.args.get("entity_id", type=int),
        "taxpayer_type": request.args.get("taxpayer_type") or None,
        "shop_id": request.args.get("shop_id", type=int),
        "customer_id": request.args.get("customer_id", type=int),
        "line_type": line_type,
        "limit": request.args.get("limit", default=10000, type=int),
    }


@bp.get("/gift-summary")
@require_any_perm("report:read", "finance:read")
def gift_summary():
    filters = _parse_gift_filters()
    data = _report_service.get_gift_summary(ctx=get_context(), **filters)
    return ok(data)


@bp.get("/gift-summary/export")
@require_any_perm("report:read", "finance:read")
def export_gift_summary():
    from decimal import Decimal

    filters = _parse_gift_filters()
    data = _report_service.get_gift_summary(ctx=get_context(), **filters)
    if data["summary"]["truncated"]:
        raise ValidationError(
            f"赠品明细超过 {data['summary']['limit']} 行，导出会缺行，请缩小日期或筛选条件后重试"
        )
    items = data["items"]

    headers = [
        "日期", "订单号", "店铺", "客户", "类型", "原因",
        "SKU编码", "商品", "规格", "数量", "单位",
        "基准数量", "基准单位", "单位成本", "成本金额",
    ]
    rows = []
    total_cost = Decimal("0.00")
    for it in items:
        cost = Decimal(str(it["cost_amount"]))
        total_cost += cost
        rows.append(
            [
                (it["order_time"] or "")[:19].replace("T", " "),
                it["order_no"],
                it["shop_name"],
                it["customer_name"],
                it["line_type_label"],
                it["line_reason"],
                it["sku_code"],
                it["product_name"],
                it["package_size"],
                float(it["quantity"]),
                it["unit"],
                float(it["base_quantity"]),
                it["base_unit"],
                float(it["unit_cost"]),
                float(cost),
            ]
        )

    n = len(items)
    summary_row = [
        "合计", f"共 {n} 行", "", "", "", "", "", "", "", "", "", "", "", "",
        float(total_cost.quantize(Decimal("0.01"))),
    ]
    excel_bytes = export_rows_to_excel_bytes(
        headers,
        rows,
        sheet_title="赠品成本汇总",
        money_cols=(15,),
        unit_price_cols=(14,),
        summary_row=summary_row,
    )
    return send_file(
        BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name="gift_summary.xlsx",
    )
