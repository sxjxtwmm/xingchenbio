"""Date, payment term, and shelf-life expiry calculation utilities."""

from __future__ import annotations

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
