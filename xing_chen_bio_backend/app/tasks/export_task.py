"""Async task: large-dataset sales performance Excel export."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.integrations.storage import ObjectStorageClient
from app.services.order_service import OrderService
from app.tasks.celery_app import celery
from app.utils.date_util import today_business
from app.utils.excel_util import export_rows_to_excel_bytes


@celery.task(name="app.tasks.export_task.export_sales_performance_async")
def export_sales_performance_async() -> dict[str, Any]:
    """Generate a sales net performance Excel file asynchronously and upload to OSS/MinIO."""
    order_service = OrderService()
    perf = order_service.get_sales_performance()

    headers = ["销售ID", "销售姓名", "订单数", "总实付", "退款额", "净销售额", "商品成本", "物流成本", "毛利"]
    rows = []
    tot_orders = 0
    tot_gross = Decimal("0.00")
    tot_refund = Decimal("0.00")
    tot_net = Decimal("0.00")
    tot_cost = Decimal("0.00")
    tot_ship = Decimal("0.00")
    tot_gp = Decimal("0.00")
    for r in perf:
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
        f"共 {len(perf)} 人",
        tot_orders,
        float(tot_gross),
        float(tot_refund),
        float(tot_net),
        float(tot_cost),
        float(tot_ship),
        float(tot_gp),
    ]
    payload = export_rows_to_excel_bytes(
        headers,
        rows,
        sheet_title="销售净业绩",
        money_cols=(4, 5, 6, 7, 8, 9),
        summary_row=summary_row,
    )
    filename = f"sales_performance_{today_business().isoformat()}.xlsx"
    url = ObjectStorageClient().upload_bytes(
        category="exports",
        filename=filename,
        content=payload,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    return {"rows": len(rows), "download_url": url}