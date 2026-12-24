"""Date, payment term, and shelf-life expiry calculation utilities."""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone

# 业务统一使用北京时间（UTC+8），避免 00:00-08:00 期间 UTC 日期落后一天
BUSINESS_TZ = timezone(timedelta(hours=8))


def utcnow() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def business_now() -> datetime:
    """Return timezone-aware Beijing datetime."""
    return datetime.now(BUSINESS_TZ)


def today_business() -> date:
    """Return current Beijing business date (used for expiry / FEFO / document dates)."""
    return business_now().date()


def today_utc() -> date:
    """Return current UTC date.

    Deprecated for business logic: expiry/FEFO comparisons must use `today_business()`.
    """
    return utcnow().date()


def calc_due_date(base_date: date, payment_terms_days: int = 0) -> date:
    """Compute receivable/payable due date given net payment days (e.g. Net 30 / Net 60)."""
    if payment_terms_days < 0:
        raise ValueError("payment_terms_days must be non-negative")
    return base_date + timedelta(days=payment_terms_days)


def calc_monthly_due_date(ref_date: date, due_day: int = 15) -> date:
    """Compute next-month settlement due date for natural-month billing.

    Orders in month M (1st..last day) are due on day `due_day` of month M+1.
    If `due_day` exceeds the number of days in M+1 (e.g. due_day=31 for February),
    it clamps to the last day of M+1 (so 31 means 'end of next month').
    """
    clamped_req = max(1, min(int(due_day or 15), 31))
    if ref_date.month == 12:
        next_year, next_month = ref_date.year + 1, 1
    else:
        next_year, next_month = ref_date.year, ref_date.month + 1
    last_day = calendar.monthrange(next_year, next_month)[1]
    return date(next_year, next_month, min(clamped_req, last_day))


def natural_month_bounds(period: str) -> tuple[date, date]:
    """Parse 'YYYY-MM' into (first_day, last_day) of that calendar month."""
    parts = period.strip().split("-")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise ValueError("账期格式必须为 YYYY-MM")
    year, month = int(parts[0]), int(parts[1])
    if year < 2000 or year > 2100:
        raise ValueError("账期年份必须在 2000-2100 之间")
    if month < 1 or month > 12:
        raise ValueError("账期月份必须在 01-12 之间")
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def parse_iso_date(raw: str | None, field_name: str = "date") -> date | None:
    """Safely parse a YYYY-MM-DD query param, raising ValidationError (422) on bad input."""
    if raw is None or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        from app.core.exceptions import ValidationError

        raise ValidationError(f"参数 {field_name} 日期格式无效，应为 YYYY-MM-DD") from exc


def validate_date_range(
    start_date: date | None,
    end_date: date | None,
    *,
    max_days: int | None = None,
) -> None:
    """Ensure start_date <= end_date when both bounds are provided.

    ``max_days`` optionally caps the inclusive span (end - start + 1) so report
    queries cannot scan unbounded multi-year histories synchronously.
    """
    if start_date is not None and end_date is not None and start_date > end_date:
        from app.core.exceptions import ValidationError

        raise ValidationError("开始日期不能晚于结束日期")
    if (
        max_days is not None
        and start_date is not None
        and end_date is not None
        and (end_date - start_date).days + 1 > max_days
    ):
        from app.core.exceptions import ValidationError

        raise ValidationError(f"查询日期跨度不能超过 {max_days} 天，请缩小时间范围后重试")


def days_until_expiry(expiry_date: date, ref_date: date | None = None) -> int:
    """Compute remaining days until a raw material batch expires (negative if expired)."""
    current = ref_date or today_business()
    return (expiry_date - current).days


def is_near_expiry(
    expiry_date: date,
    *,
    warning_days: int = 90,
    ref_date: date | None = None,
) -> bool:
    """Return True if batch is not yet expired and expires within warning_days."""
    remaining = days_until_expiry(expiry_date, ref_date=ref_date)
    return 0 <= remaining <= warning_days
