"""Business document number generator (ORD / PO / DN / RN / SMP / PAY / REF / QT / LOT)."""

from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

# 统一采用北京时间（UTC+8），避免 00:00-08:00 跨天导致单号日期落后一天
CN_TZ = timezone(timedelta(hours=8))


def now_cn() -> datetime:
    """Return timezone-aware Beijing time (UTC+8)."""
    return datetime.now(CN_TZ)


def today_cn() -> date:
    """Return current Beijing calendar date (UTC+8)."""
    return now_cn().date()


def generate_doc_no(
    prefix: str,
    *,
    seq: int | None = None,
    dt: datetime | None = None,
    seq_width: int = 4,
) -> str:
    """Generate a standardized document number such as ORD202612010001 or ORD20261201A3F9C1."""
    now = dt or now_cn()
    date_part = now.strftime("%Y%m%d")
    clean_prefix = prefix.strip().upper()
    if seq is not None:
        suffix = f"{seq:0{seq_width}d}"
    else:
        suffix = secrets.token_hex(3).upper()
    return f"{clean_prefix}{date_part}{suffix}"


def next_doc_no(
    *,
    company_id: int,
    prefix: str,
    biz_date: date | None = None,
    seq_width: int = 4,
    commit: bool = False,
) -> str:
    """Atomically allocate a daily monotonically increasing document number per company & prefix.

    Reuses `inbound_no_seq` with `inbound_type='DOC_<PREFIX>'`, `warehouse_code='DOC'`
    so every document type gets collision-free daily sequences in Beijing time, e.g.
    `ORD202612020001`, `PO202612020001`, `DN202612020001`, `PAY202612020001`.
    """
    from app.extensions import db
    from app.models.inventory import InboundNoSeq

    clean_prefix = prefix.strip().upper()
    d = biz_date or today_cn()
    date_str = d.strftime("%Y%m%d")
    seq_type = f"DOC_{clean_prefix}"[:16]

    stmt = select(InboundNoSeq).where(
        InboundNoSeq.company_id == company_id,
        InboundNoSeq.inbound_type == seq_type,
        InboundNoSeq.biz_date == date_str,
        InboundNoSeq.warehouse_code == "DOC",
    )
    if db.engine.dialect.name != "sqlite":
        stmt = stmt.with_for_update()

    row = db.session.scalars(stmt).first()
    if row is None:
        try:
            with db.session.begin_nested():
                row = InboundNoSeq(
                    company_id=company_id,
                    inbound_type=seq_type,
                    biz_date=date_str,
                    warehouse_code="DOC",
                    current_seq=1,
                )
                db.session.add(row)
                db.session.flush()
            seq = 1
        except IntegrityError:
            row = db.session.scalars(stmt).first()
            assert row is not None
            row.current_seq = int(row.current_seq) + 1
            db.session.flush()
            seq = int(row.current_seq)
    else:
        row.current_seq = int(row.current_seq) + 1
        db.session.flush()
        seq = int(row.current_seq)

    if commit:
        db.session.commit()
    return f"{clean_prefix}{date_str}{seq:0{seq_width}d}"


def format_inbound_no(
    inbound_type: str,
    warehouse_code: str,
    seq: int,
    *,
    biz_date: date | None = None,
    seq_width: int = 4,
) -> str:
    """Format standardized inbound number: {TYPE}{YYYYMMDD}-{WH_CODE}-{SEQ:04d}.

    Example: CG20261202-WK-0001
    """
    d = biz_date or today_cn()
    date_part = d.strftime("%Y%m%d")
    clean_type = inbound_type.strip().upper()
    clean_wh = warehouse_code.strip().upper() or "WH0"
    return f"{clean_type}{date_part}-{clean_wh}-{seq:0{seq_width}d}"


def format_batch_no(
    seq: int,
    *,
    biz_date: date | None = None,
    seq_width: int = 4,
) -> str:
    """Format independent auto-generated material lot/batch number: LOT{YYYYMMDD}-{SEQ:04d}.

    Example: LOT20261202-0001
    """
    d = biz_date or today_cn()
    date_part = d.strftime("%Y%m%d")
    return f"LOT{date_part}-{seq:0{seq_width}d}"
