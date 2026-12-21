"""Business document number generator (ORD / PO / DN / RN / SMP / PAY / REF / QT / LOT)."""

from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError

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


def allocate_daily_seq(
    *,
    company_id: int,
    inbound_type: str,
    biz_date_str: str,
    warehouse_code: str,
) -> int:
    """Atomically increment and return daily sequence across SQLite, MySQL, and PostgreSQL."""
    from app.extensions import db
    from app.models.inventory import InboundNoSeq

    conditions = (
        InboundNoSeq.company_id == company_id,
        InboundNoSeq.inbound_type == inbound_type,
        InboundNoSeq.biz_date == biz_date_str,
        InboundNoSeq.warehouse_code == warehouse_code,
    )
    allocated = False
    for _attempt in range(3):
        updated = db.session.execute(
            update(InboundNoSeq)
            .where(*conditions)
            .values(current_seq=InboundNoSeq.current_seq + 1)
            .execution_options(synchronize_session=False)
        )
        if updated.rowcount > 0:
            allocated = True
            break
        try:
            with db.session.begin_nested():
                row = InboundNoSeq(
                    company_id=company_id,
                    inbound_type=inbound_type,
                    biz_date=biz_date_str,
                    warehouse_code=warehouse_code,
                    current_seq=1,
                )
                db.session.add(row)
                db.session.flush()
            return 1
        except (IntegrityError, OperationalError) as exc:
            # Handle concurrent first-of-day insert race or MySQL InnoDB gap-lock deadlock (1213)
            if isinstance(exc, OperationalError) and "1213" not in str(exc) and "deadlock" not in str(exc).lower():
                raise
            continue

    if not allocated:
        from app.core.exceptions import ConflictError

        raise ConflictError("单号流水号并发分配冲突，请稍后重试")

    stmt = select(InboundNoSeq.current_seq).where(*conditions)
    if db.engine.dialect.name != "sqlite":
        stmt = stmt.with_for_update()
    seq_val = db.session.scalar(stmt)
    if seq_val is None:
        from app.core.exceptions import ConflictError

        raise ConflictError("单号流水号读取异常，请稍后重试")
    return int(seq_val)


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

    clean_prefix = prefix.strip().upper()
    d = biz_date or today_cn()
    date_str = d.strftime("%Y%m%d")
    seq_type = f"DOC_{clean_prefix}"[:16]

    seq = allocate_daily_seq(
        company_id=company_id,
        inbound_type=seq_type,
        biz_date_str=date_str,
        warehouse_code="DOC",
    )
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
