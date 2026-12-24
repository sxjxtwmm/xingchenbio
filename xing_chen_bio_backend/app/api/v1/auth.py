"""Authentication, RBAC management, audit logs and idempotency tokens."""

from __future__ import annotations

from flask import Blueprint, g, request
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required

from app.core.context import get_context
from app.core.decorators import (
    require_auth,
    require_perm,
    require_super_admin,
    validate_body,
    validate_query,
)
from app.core.response import ok, paginate
from app.schemas.auth import (
    AssignIdsSchema,
    AuditLogQuerySchema,
    ChangePasswordSchema,
    IdempotencyTokenRequestSchema,
    LoginRequest,
    PermissionCreateSchema,
    RoleCreateSchema,
    RoleUpdateSchema,
    UserCreateSchema,
    UserUpdateSchema,
)
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.post("/login")
@validate_body(LoginRequest)
def login():
    body: LoginRequest = g.body
    # 取直连对端 IP；经 Nginx 反代时需设置 TRUSTED_PROXY_HOPS=1 启用 ProxyFix，
    # 否则 remote_addr 会是代理地址。不直接信任可被客户端伪造的 X-Forwarded-For。
    client_ip = request.remote_addr or ""
    data = AuthService.login(
        username=body.username, password=body.password, client_ip=client_ip
    )
    return ok(data, message="登录成功")


@bp.post("/refresh")
@jwt_required(refresh=True)
def refresh_token():
    user_id = int(get_jwt_identity())
    return ok(AuthService.refresh(user_id=user_id, token_claims=get_jwt()))


@bp.post("/logout")
@require_auth
def logout():
    ctx = get_context()
    AuthService.logout(user_id=ctx.user_id)
    return ok(message="已退出登录")


@bp.get("/me")
@require_auth
def current_user():
    ctx = get_context()
    return ok(
        {
            "id": ctx.user_id,
            "user_id": ctx.user_id,
            "username": ctx.username,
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
    data = AuthService.change_own_password(user_id=ctx.user_id, payload=g.body)
    return ok(data, message="密码已修改")


@bp.post("/users")
@require_super_admin
@validate_body(UserCreateSchema)
def create_user():
    data = AuthService.create_user(payload=g.body)
    return ok(data, status_code=201)


@bp.get("/users")
@require_super_admin
def list_users():
    return ok(AuthService.list_users())


@bp.patch("/users/<int:user_id>")
@require_super_admin
@validate_body(UserUpdateSchema)
def update_user(user_id: int):
    data = AuthService.update_user(user_id=user_id, payload=g.body)
    return ok(data)


@bp.post("/users/<int:user_id>/unlock")
@require_super_admin
def unlock_user(user_id: int):
    data = AuthService.unlock_user(user_id=user_id)
    return ok(data, message="账号已解锁")


@bp.delete("/users/<int:user_id>")
@require_super_admin
def delete_user(user_id: int):
    AuthService.delete_user(user_id=user_id)
    return ok(message="账号已删除")


@bp.post("/users/<int:user_id>/roles")
@require_super_admin
@validate_body(AssignIdsSchema)
def assign_user_roles(user_id: int):
    body: AssignIdsSchema = g.body
    data = AuthService.assign_user_roles(user_id=user_id, role_ids=body.ids)
    return ok(data)


@bp.post("/roles")
@require_super_admin
@validate_body(RoleCreateSchema)
def create_role():
    data = AuthService.create_role(payload=g.body)
    return ok(data, status_code=201)


@bp.post("/roles/seed-presets")
@require_super_admin
def seed_preset_roles():
    created = AuthService.seed_preset_roles()
    return ok(created, message=f"已初始化 {len(created)} 个预设岗位角色")


@bp.get("/roles")
@require_super_admin
def list_roles():
    return ok(AuthService.list_roles())


@bp.put("/roles/<int:role_id>")
@require_super_admin
@validate_body(RoleUpdateSchema)
def update_role(role_id: int):
    data = AuthService.update_role(role_id=role_id, payload=g.body)
    return ok(data)


@bp.delete("/roles/<int:role_id>")
@require_super_admin
def delete_role(role_id: int):
    AuthService.delete_role(role_id=role_id)
    return ok(message="角色已删除")


@bp.post("/roles/<int:role_id>/permissions")
@require_super_admin
@validate_body(AssignIdsSchema)
def assign_role_permissions(role_id: int):
    body: AssignIdsSchema = g.body
    data = AuthService.assign_role_permissions(role_id=role_id, permission_ids=body.ids)
    return ok(data)


@bp.post("/permissions")
@require_super_admin
@validate_body(PermissionCreateSchema)
def create_permission():
    return ok(AuthService.create_permission(payload=g.body), status_code=201)


@bp.get("/permissions")
@require_super_admin
def list_permissions():
    return ok(AuthService.list_permissions())


@bp.get("/audit-logs")
@require_perm("auth:audit")
@validate_query(AuditLogQuerySchema)
def list_audit_logs():
    query: AuditLogQuerySchema = g.query
    items, total = AuthService.list_audit_logs(query=query)
    return paginate(items, total=total, page=query.page, page_size=query.page_size)


@bp.post("/idempotency-token")
@require_auth
@validate_body(IdempotencyTokenRequestSchema)
def issue_idempotency_token():
    ctx = get_context()
    biz_type = (g.body.biz_type or "generic").strip() or "generic"
    data = IdempotencyService.issue_token(user_id=ctx.user_id, biz_type=biz_type)
    return ok(data)
