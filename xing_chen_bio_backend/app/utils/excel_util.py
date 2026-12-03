"""Stateless Excel export helpers (statements, delivery notes, COA tables)."""

from __future__ import annotations

from io import BytesIO
from typing import Any, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_excel_cell(value: Any) -> Any:
    """Prevent CSV/Excel formula injection (DDE / spreadsheet macro execution) on untrusted strings."""
    if value is None:
        return ""
    if isinstance(value, str) and value and value[0] in _FORMULA_PREFIXES:
        return f"'{value}"
    return value


def export_rows_to_excel_bytes(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    sheet_title: str = "Sheet1",
) -> bytes:
    """Render tabular data into an in-memory .xlsx byte payload."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    center = Alignment(horizontal="center", vertical="center")

    ws.append([sanitize_excel_cell(h) for h in headers])
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center

    for row in rows:
        ws.append([sanitize_excel_cell(v) for v in row])

    # Auto-fit column widths with sane bounds
    for column_cells in ws.columns:
        max_len = max((len(str(c.value or "")) for c in column_cells), default=10)
        col_letter = column_cells[0].column_letter
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 45)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_statement_excel(
    customer_name: str,
    period_label: str,
    records: Sequence[dict[str, Any]],
) -> bytes:
    """Render a B2B customer reconciliation statement workbook."""
    headers = ["对账客户", "账期", "订单号", "下单日期", "应收金额", "已收金额", "未收余额", "备注"]
    rows = [
        [
            customer_name,
            period_label,
            r.get("order_no", ""),
            r.get("order_date", ""),
            r.get("receivable_amount", 0),
            r.get("paid_amount", 0),
            r.get("unpaid_amount", 0),
            r.get("remark", ""),
        ]
        for r in records
    ]
    return export_rows_to_excel_bytes(headers, rows, sheet_title="客户对账单")
