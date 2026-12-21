"""Auth & RBAC models (sql/00_schema_xing_chen_bio.sql)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from werkzeug.security import check_password_hash, generate_password_hash

from app.core.constants import DataScope
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class UserAccount(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "auth_user_account"
    __table_args__ = (
        UniqueConstraint("company_id", "username", "deleted_at", name="uk_auth_user_company_name"),
    )

    username: Mapped[str] = mapped_column(String(64), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    employee_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True, index=True)
    is_super_admin: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=0)
    data_scope: Mapped[str] = mapped_column(String(20), nullable=False, default=DataScope.SELF.value)
    status: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=1)
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)


class Role(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "auth_role"
    __table_args__ = (
        UniqueConstraint("company_id", "role_code", "deleted_at", name="uk_auth_role_code"),
    )

    role_code: Mapped[str] = mapped_column(String(64), nullable=False)
    role_name: Mapped[str] = mapped_column(String(64), nullable=False)
    data_scope: Mapped[str] = mapped_column(String(20), nullable=False, default=DataScope.SELF.value)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")


class Permission(BaseModel, CreatedOnlyMixin):
    __tablename__ = "auth_permission"

    perm_code: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    perm_name: Mapped[str] = mapped_column(String(128), nullable=False)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)


class UserRole(BaseModel, TenantMixin, CreatedOnlyMixin):
    __tablename__ = "auth_user_role"
    __table_args__ = (
        UniqueConstraint("company_id", "user_id", "role_id", name="uk_auth_user_role"),
    )

    user_id: Mapped[int] = mapped_column(UBigInt, nullable=False, index=True)
    role_id: Mapped[int] = mapped_column(UBigInt, nullable=False, index=True)


class RolePermission(BaseModel, TenantMixin, CreatedOnlyMixin):
    __tablename__ = "auth_role_permission"
    __table_args__ = (
        UniqueConstraint("company_id", "role_id", "permission_id", name="uk_auth_role_perm"),
    )

    role_id: Mapped[int] = mapped_column(UBigInt, nullable=False, index=True)
    permission_id: Mapped[int] = mapped_column(UBigInt, nullable=False, index=True)


class AuditLog(BaseModel, TenantMixin, CreatedOnlyMixin):
    __tablename__ = "auth_audit_log"

    operator_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    module: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    biz_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class IdempotencyRecord(BaseModel, TenantMixin, CreatedOnlyMixin):
    """Transaction-safe idempotency registry preventing duplicate retries on write APIs."""

    __tablename__ = "idempotency_record"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "biz_type",
            "idempotency_key",
            name="uk_idem_company_biz_key",
        ),
    )

    biz_type: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    biz_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    response_json: Mapped[str | None] = mapped_column(Text, nullable=True)
