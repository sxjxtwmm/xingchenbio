"""Authentication & RBAC schemas."""

from __future__ import annotations

import re

from pydantic import Field, field_validator

from app.core.constants import DataScope
from app.schemas.base import AppSchema, PaginationQuery


def _validate_strong_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("密码长度不能少于 8 位")
    if not (re.search(r"[A-Za-z]", value) and re.search(r"\d", value)):
        raise ValueError("密码必须同时包含字母和数字")
    return value


class LoginRequest(AppSchema):
    company_code: str = Field(..., min_length=1, max_length=64)
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class RegisterCompanyAdminRequest(AppSchema):
    company_code: str = Field(..., min_length=2, max_length=64)
    company_name: str = Field(..., min_length=2, max_length=128)
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)
    employee_name: str = Field(default="系统管理员", max_length=64)

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return _validate_strong_password(v)


class UserCreateSchema(AppSchema):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=8, max_length=128)
    employee_id: int | None = None
    data_scope: DataScope = DataScope.SELF
    is_super_admin: int = Field(default=0, ge=0, le=1)
    role_ids: list[int] = Field(default_factory=list)

    @field_validator("password")
    @classmethod
    def check_password_strength(cls, v: str) -> str:
        return _validate_strong_password(v)


class UserUpdateSchema(AppSchema):
    employee_id: int | None = None
    data_scope: DataScope | None = None
    status: int | None = Field(default=None, ge=0, le=1)
    new_password: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_new_password_strength(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_strong_password(v)


class ChangePasswordSchema(AppSchema):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def check_new_password_strength(cls, v: str) -> str:
        return _validate_strong_password(v)


class RoleCreateSchema(AppSchema):
    role_code: str = Field(..., min_length=2, max_length=64)
    role_name: str = Field(..., min_length=1, max_length=64)
    data_scope: DataScope = DataScope.SELF
    remark: str = ""


class RoleUpdateSchema(AppSchema):
    role_name: str | None = Field(default=None, min_length=1, max_length=64)
    data_scope: DataScope | None = None
    remark: str | None = None


class PermissionCreateSchema(AppSchema):
    perm_code: str = Field(..., min_length=2, max_length=128)
    perm_name: str = Field(..., min_length=1, max_length=128)
    resource: str = Field(..., min_length=1, max_length=64)
    action: str = Field(..., min_length=1, max_length=32)


class AssignIdsSchema(AppSchema):
    ids: list[int] = Field(default_factory=list)


class AuditLogQuerySchema(PaginationQuery):
    module: str | None = None
    action: str | None = None
    biz_id: str | None = None
