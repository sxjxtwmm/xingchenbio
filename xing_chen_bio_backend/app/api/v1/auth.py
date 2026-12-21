"""Authentication, RBAC management (users/roles/permissions), and audit log endpoints."""

from __future__ import annotations

import hmac

from flask import Blueprint, current_app, g, request
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required
from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO
from app.core.context import get_company_id, get_context
from app.core.decorators import require_auth, require_perm, validate_body, validate_query
from app.core.exceptions import PermissionDeniedError
from app.core.response import ok, paginate
from app.extensions import db
from app.models.org import Company
from app.schemas.auth import (
    AssignIdsSchema,
    AuditLogQuerySchema,
    ChangePasswordSchema,
    LoginRequest,
    PermissionCreateSchema,
    RegisterCompanyAdminRequest,
    RoleCreateSchema,
    RoleUpdateSchema,
    UserCreateSchema,
    UserUpdateSchema,
)
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.post("/bootstrap")
@validate_body(RegisterCompanyAdminRequest)
def bootstrap_tenant():
    """Bootstrap initial tenant company & super-admin (guarded in production)."""
    allow = bool(current_app.config.get("ALLOW_TENANT_BOOTSTRAP", False))
    secret = str(current_app.config.get("BOOTSTRAP_SECRET", "") or "")
    header_secret = request.headers.get("X-Bootstrap-Secret", "")
    existing_companies = int(
        db.session.scalar(
            select(func.count(Company.id)).where(Company.deleted_at == DELETED_AT_ZERO)
        )
        or 0
    )
    if existing_companies > 0 and not allow:
        if not secret or not hmac.compare_digest(header_secret, secret):
            raise PermissionDeniedError("系统已完成初始化，已禁止公开创建新租户")
    body: RegisterCompanyAdminRequest = g.body
    data = AuthService.bootstrap_company_admin(**body.model_dump())
    return ok(data, message="租户初始化成功", status_code=201)


@bp.post("/login")
@validate_body(LoginRequest)
def login():
    body: LoginRequest = g.body
    data = AuthService.login(
        company_code=body.company_code,
        username=body.username,
        password=body.password,
    )
    return ok(data, message="登录成功")


@bp.post("/refresh")
@jwt_required(refresh=True)
def refresh_token():
    user_id = int(get_jwt_identity())
    return ok(AuthService.refresh(user_id=user_id, token_claims=get_jwt()))


@bp.get("/me")
@require_auth
def current_user():
    ctx = get_context()
    return ok(
        {
            "user_id": ctx.user_id,
            "username": ctx.username,
            "company_id": ctx.company_id,
            "employee_id": ctx.employee_id,
            "roles": ctx.roles,
            "permissions": sorted(ctx.permissions),
            "data_scope": ctx.data_scope,
            "shop_ids": ctx.shop_ids,
            "is_super_admin": ctx.is_super_admin,
        }
    )


@bp.post("/change-password")
@require_auth
@validate_body(ChangePasswordSchema)
def change_password():
    ctx = get_context()
    data = AuthService.change_own_password(
        company_id=get_company_id(),
        user_id=ctx.user_id,
        payload=g.body,
    )
    return ok(data, message="密码已修改")


@bp.post("/users")
@require_perm("auth:manage")
@validate_body(UserCreateSchema)
def create_user():
    data = AuthService.create_user(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.get("/users")
@require_perm("auth:manage")
def list_users():
    return ok(AuthService.list_users(company_id=get_company_id()))


@bp.patch("/users/<int:user_id>")
@require_perm("auth:manage")
@validate_body(UserUpdateSchema)
def update_user(user_id: int):
    data = AuthService.update_user(
        company_id=get_company_id(), user_id=user_id, payload=g.body
    )
    return ok(data)


@bp.delete("/users/<int:user_id>")
@require_perm("auth:manage")
def delete_user(user_id: int):
    AuthService.delete_user(company_id=get_company_id(), user_id=user_id)
    return ok(message="账号已删除")


@bp.post("/users/<int:user_id>/roles")
@require_perm("auth:manage")
@validate_body(AssignIdsSchema)
def assign_user_roles(user_id: int):
    body: AssignIdsSchema = g.body
    data = AuthService.assign_user_roles(
        company_id=get_company_id(), user_id=user_id, role_ids=body.ids
    )
    return ok(data)


@bp.post("/roles")
@require_perm("auth:manage")
@validate_body(RoleCreateSchema)
def create_role():
    data = AuthService.create_role(company_id=get_company_id(), payload=g.body)
    return ok(data, status_code=201)


@bp.post("/roles/seed-presets")
@require_perm("auth:manage")
def seed_preset_roles():
    created = AuthService.seed_preset_roles(company_id=get_company_id())
    return ok(created, message=f"已初始化 {len(created)} 个预设岗位角色")


@bp.get("/roles")
@require_perm("auth:manage")
def list_roles():
    return ok(AuthService.list_roles(company_id=get_company_id()))


@bp.put("/roles/<int:role_id>")
@require_perm("auth:manage")
@validate_body(RoleUpdateSchema)
def update_role(role_id: int):
    data = AuthService.update_role(
        company_id=get_company_id(), role_id=role_id, payload=g.body
    )
    return ok(data)


@bp.delete("/roles/<int:role_id>")
@require_perm("auth:manage")
def delete_role(role_id: int):
    AuthService.delete_role(company_id=get_company_id(), role_id=role_id)
    return ok(message="角色已删除")


@bp.post("/roles/<int:role_id>/permissions")
@require_perm("auth:manage")
@validate_body(AssignIdsSchema)
def assign_role_permissions(role_id: int):
    body: AssignIdsSchema = g.body
    data = AuthService.assign_role_permissions(
        company_id=get_company_id(), role_id=role_id, permission_ids=body.ids
    )
    return ok(data)


@bp.post("/permissions")
@require_perm("auth:manage")
@validate_body(PermissionCreateSchema)
def create_permission():
    return ok(AuthService.create_permission(payload=g.body), status_code=201)


@bp.get("/permissions")
@require_perm("auth:manage")
def list_permissions():
    return ok(AuthService.list_permissions())


@bp.get("/audit-logs")
@require_perm("auth:audit")
@validate_query(AuditLogQuerySchema)
def list_audit_logs():
    query: AuditLogQuerySchema = g.query
    items, total = AuthService.list_audit_logs(company_id=get_company_id(), query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.post("/idempotency-token")
@require_auth
def issue_idempotency_token():
    """Issue a server-signed idempotency key for write forms (purchase receive, payment, refund, settle)."""
    ctx = get_context()
    body = request.get_json(silent=True) or {}
    biz_type = str(body.get("biz_type") or "generic")
    data = IdempotencyService.issue_token(
        company_id=get_company_id(),
        user_id=ctx.user_id,
        biz_type=biz_type,
    )
    return ok(data)
