"""Stateless Excel export helpers (statements, delivery notes, COA tables)."""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from typing import Any, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_MONEY_FMT = "#,##0.00"
_UNIT_PRICE_FMT = "#,##0.0000"


def _display_width(text: str) -> int:
    """Estimate Excel visual width counting CJK/full-width characters as 2."""
    width = 0
    for ch in text:
        width += 2 if ord(ch) > 127 else 1
    return width


def sanitize_excel_cell(value: Any) -> Any:
    """Prevent CSV/Excel formula injection (DDE / spreadsheet macro execution) on untrusted strings."""
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, str) and value and value[0] in _FORMULA_PREFIXES:
        return f"'{value}"
    return value


def export_rows_to_excel_bytes(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    sheet_title: str = "Sheet1",
    money_cols: Sequence[int] = (),
    unit_price_cols: Sequence[int] = (),
    summary_row: Sequence[Any] | None = None,
) -> bytes:
    """Render tabular data into an in-memory .xlsx byte payload with financial formatting."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    center = Alignment(horizontal="center", vertical="center")
    right = Alignment(horizontal="right", vertical="center")
    money_col_set = set(money_cols)
    unit_price_col_set = set(unit_price_cols)

    ws.append([sanitize_excel_cell(h) for h in headers])
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center

    for row in rows:
        ws.append([sanitize_excel_cell(v) for v in row])
        cur_row = ws.max_row
        for col_idx in money_col_set:
            if 1 <= col_idx <= len(headers):
                c = ws.cell(row=cur_row, column=col_idx)
                c.number_format = _MONEY_FMT
                c.alignment = right
        for col_idx in unit_price_col_set:
            if 1 <= col_idx <= len(headers):
                c = ws.cell(row=cur_row, column=col_idx)
                c.number_format = _UNIT_PRICE_FMT
                c.alignment = right

    if summary_row is not None:
        ws.append([sanitize_excel_cell(v) for v in summary_row])
        sum_row_idx = ws.max_row
        sum_font = Font(bold=True, color="171717")
        sum_fill = PatternFill(start_color="EEF3F1", end_color="EEF3F1", fill_type="solid")
        top_border = Border(top=Side(style="thin", color="889993"))
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=sum_row_idx, column=col_idx)
            c.font = sum_font
            c.fill = sum_fill
            c.border = top_border
            if col_idx in money_col_set:
                c.number_format = _MONEY_FMT
                c.alignment = right
            elif col_idx in unit_price_col_set:
                c.number_format = _UNIT_PRICE_FMT
                c.alignment = right

    # Auto-fit column widths with CJK-aware visual width
    for col_idx, column_cells in enumerate(ws.columns, start=1):
        max_len = 0
        for c in column_cells:
            if c.value is None:
                continue
            if col_idx in unit_price_col_set and isinstance(c.value, (int, float)):
                formatted = f"{c.value:,.4f}"
                max_len = max(max_len, len(formatted))
            elif col_idx in money_col_set and isinstance(c.value, (int, float)):
                formatted = f"{c.value:,.2f}"
                max_len = max(max_len, len(formatted))
            else:
                max_len = max(max_len, _display_width(str(c.value)))
        col_letter = column_cells[0].column_letter
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 48)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_statement_excel(
    customer_name: str,
    period_label: str,
    records: Sequence[dict[str, Any]],
) -> bytes:
    """Render a B2B customer reconciliation statement workbook with totals & financial formatting."""
    headers = [
        "对账客户",
        "账期",
        "订单号",
        "下单日期",
        "订单总额",
        "退款金额",
        "净应收金额",
        "净已收金额",
        "待收余额",
        "备注",
    ]
    total_order = Decimal("0.00")
    total_refund = Decimal("0.00")
    total_receivable = Decimal("0.00")
    total_paid = Decimal("0.00")
    total_unpaid = Decimal("0.00")

    rows: list[list[Any]] = []
    for r in records:
        order_amt = Decimal(str(r.get("order_amount", r.get("receivable_amount", 0))))
        refund_amt = Decimal(str(r.get("refund_amount", 0)))
        rec_amt = Decimal(str(r.get("receivable_amount", 0)))
        paid_amt = Decimal(str(r.get("paid_amount", 0)))
        unpaid_amt = Decimal(str(r.get("unpaid_amount", 0)))

        total_order += order_amt
        total_refund += refund_amt
        total_receivable += rec_amt
        total_paid += paid_amt
        total_unpaid += unpaid_amt

        rows.append(
            [
                customer_name,
                period_label,
                r.get("order_no", ""),
                r.get("order_date", ""),
                float(order_amt),
                float(refund_amt),
                float(rec_amt),
                float(paid_amt),
                float(unpaid_amt),
                r.get("remark", ""),
            ]
        )

    summary_row = [
        "合计",
        f"共 {len(records)} 笔",
        "",
        "",
        float(total_order),
        float(total_refund),
        float(total_receivable),
        float(total_paid),
        float(total_unpaid),
        "",
    ]
    return export_rows_to_excel_bytes(
        headers,
        rows,
        sheet_title="客户对账单",
        money_cols=(5, 6, 7, 8, 9),
        summary_row=summary_row,
    )
