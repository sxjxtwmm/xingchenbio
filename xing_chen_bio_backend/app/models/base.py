"""Base ORM mixins aligned with xing_chen_bio MySQL conventions.

Key conventions:
- Primary key: BIGINT UNSIGNED AUTO_INCREMENT (INTEGER in SQLite for tests)
- Soft delete: `deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'`
  (records with deleted_at == '1970-01-01 00:00:00' are active)
- Permanent/ledger tables do NOT inherit SoftDeleteMixin.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, SmallInteger, func, text
from sqlalchemy.dialects.mysql import BIGINT, TINYINT
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import DELETED_AT_ZERO
from app.extensions import db

# MySQL BIGINT UNSIGNED / SQLite INTEGER (supports autoincrement in SQLite)
PKInt = BigInteger().with_variant(BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")
UBigInt = BigInteger().with_variant(BIGINT(unsigned=True), "mysql")
UTinyInt = SmallInteger().with_variant(TINYINT(unsigned=True), "mysql")


def _now_naive() -> datetime:
    """Return naive current Beijing datetime (UTC+8, second precision) independent of container OS TZ."""
    from app.utils.date_util import business_now

    return business_now().replace(tzinfo=None, microsecond=0)


class CreatedOnlyMixin:
    """Tables with only created_at column (ledgers, link tables, immutable items)."""

    created_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        default=_now_naive,
        server_default=func.now(),
    )


class TimestampMixin:
    """Standard created_at / updated_at DATETIME columns."""

    created_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        default=_now_naive,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        default=_now_naive,
        onupdate=_now_naive,
        server_default=func.now(),
    )


class SoftDeleteMixin:
    """MySQL unique-index-friendly sentinel soft-delete (`1970-01-01 00:00:00` = active)."""

    deleted_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=DELETED_AT_ZERO,
        server_default=text("'1970-01-01 00:00:00'"),
    )

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at != DELETED_AT_ZERO

    def soft_delete(self) -> None:
        self.deleted_at = _now_naive()


class TenantMixin:
    """Multi-tenant isolation column."""

    company_id: Mapped[int] = mapped_column(UBigInt, nullable=False, index=True)


class SharedTenantMixin:
    """Multi-tenant column supporting company_id=0 for global shared records."""

    company_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0, index=True)


class BaseModel(db.Model):
    """Abstract base model with BIGINT UNSIGNED primary key and dict serializer."""

    __abstract__ = True

    id: Mapped[int] = mapped_column(PKInt, primary_key=True, autoincrement=True)

    def to_dict(self, exclude: set[str] | None = None) -> dict[str, Any]:
        excluded = exclude or set()
        return {
            col.name: getattr(self, col.name)
            for col in self.__table__.columns
            if col.name not in excluded
        }
