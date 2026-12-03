"""Async task: large-dataset sales performance Excel export."""

from __future__ import annotations

from typing import Any

from app.integrations.storage import ObjectStorageClient
from app.services.order_service import OrderService
from app.tasks.celery_app import celery
from app.utils.date_util import today_business
from app.utils.excel_util import export_rows_to_excel_bytes


@celery.task(name="app.tasks.export_task.export_sales_performance_async")
def export_sales_performance_async(company_id: int) -> dict[str, Any]:
    """Generate a sales net performance Excel file asynchronously and upload to OSS/MinIO."""
    order_service = OrderService()
    perf = order_service.get_sales_performance(company_id=company_id)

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
        for r in perf
    ]
    payload = export_rows_to_excel_bytes(headers, rows, sheet_title="销售净业绩")
    filename = f"sales_performance_{today_business().isoformat()}.xlsx"
    url = ObjectStorageClient().upload_bytes(
        company_id=company_id,
        category="exports",
        filename=filename,
        content=payload,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    return {"company_id": company_id, "rows": len(rows), "download_url": url}
