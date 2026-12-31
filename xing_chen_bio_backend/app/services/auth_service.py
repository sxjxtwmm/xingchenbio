"""Authentication, RBAC management, audit logging, and row-level data-scope filtering."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from typing import Any

from flask import current_app, g, has_app_context, has_request_context
from flask_jwt_extended import create_access_token, create_refresh_token
from sqlalchemy import Select, delete, false, func, select

from app.core.constants import DELETED_AT_ZERO, DataScope
from app.core.context import RequestContext, get_context, get_employee_id, get_trace_id
from app.core.exceptions import (
    AuthError,
    BusinessError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from app.core.permissions import BUILTIN_PERMISSIONS, PRESET_ROLE_TEMPLATES, merge_data_scopes
from app.extensions import db, redis_client
from app.models.auth import AuditLog, Permission, Role, RolePermission, UserAccount, UserRole
from app.models.org import Employee, EmployeeShopCharge
from app.schemas.auth import (
    AuditLogQuerySchema,
    ChangePasswordSchema,
    PermissionCreateSchema,
    RoleCreateSchema,
    RoleUpdateSchema,
    UserCreateSchema,
    UserUpdateSchema,
)
from app.utils.date_util import today_business


class AuthService:
    """Handles login, token generation, RBAC management, audit trail, and data scope queries."""

    @staticmethod
    def record_audit(
        *,
        operator_id: int | None = None,
        module: str,
        action: str,
        biz_id: str | int = "",
        detail: dict[str, Any] | None = None,
        commit: bool = False,
    ) -> AuditLog:
        in_app_ctx = has_app_context()
        ctx: RequestContext | None = (
            getattr(g, "request_context", None) if in_app_ctx else None
        )
        resolved_op = operator_id
        if resolved_op is None and ctx is not None:
            resolved_op = ctx.employee_id
        trace_id = get_trace_id() if in_app_ctx else ""
        if not trace_id and ctx is not None:
            trace_id = ctx.trace_id or ""

        detail_payload = dict(detail) if detail is not None else None
        if resolved_op is None and ctx is not None and ctx.username:
            if detail_payload is None:
                detail_payload = {}
            if "operator_user_id" not in detail_payload:
                detail_payload["operator_user_id"] = ctx.user_id
            if "operator_username" not in detail_payload:
                detail_payload["operator_username"] = ctx.username

        log = AuditLog(
            operator_id=resolved_op,
            module=module,
            action=action,
            biz_id=str(biz_id),
            trace_id=trace_id,
            detail_json=(
                json.dumps(detail_payload, ensure_ascii=False, default=str)
                if detail_payload
                else None
            ),
        )
        db.session.add(log)
        if commit:
            db.session.commit()
        return log

    @staticmethod
    def ensure_builtin_permissions(*, commit: bool = True) -> dict[str, Permission]:
        """Idempotently ensure all authoritative builtin permission codes exist in `auth_permission`."""
        existing = {
            p.perm_code: p
            for p in db.session.scalars(select(Permission)).all()
        }
        added = False
        for code, name, resource, action in BUILTIN_PERMISSIONS:
            if code not in existing:
                perm = Permission(
                    perm_code=code,
                    perm_name=name,
                    resource=resource,
                    action=action,
                )
                db.session.add(perm)
                existing[code] = perm
                added = True
        if added:
            db.session.flush()
            if commit:
                db.session.commit()
        return existing

    @classmethod
    def seed_preset_roles(cls, *, commit: bool = True) -> list[dict[str, Any]]:
        """Idempotently seed preset trading-company roles (sales/shop_manager/purchaser/warehouse/finance)."""
        perm_map = cls.ensure_builtin_permissions(commit=False)
        existing_roles = {
            r.role_code: r
            for r in db.session.scalars(
                select(Role).where(
                    Role.deleted_at == DELETED_AT_ZERO,
                )
            ).all()
        }
        created_roles: list[Role] = []
        for tpl in PRESET_ROLE_TEMPLATES:
            code = str(tpl["role_code"])
            if code in existing_roles:
                continue
            role = Role(
                role_code=code,
                role_name=str(tpl["role_name"]),
                data_scope=str(tpl["data_scope"]),
                remark=str(tpl.get("remark", "")),
            )
            db.session.add(role)
            db.session.flush()
            for pcode in tpl.get("perms", []):  # type: ignore[union-attr]
                perm = perm_map.get(str(pcode))
                if perm is not None:
                    db.session.add(
                        RolePermission(
                            role_id=role.id,
                            permission_id=perm.id,
                        )
                    )
            created_roles.append(role)
        if commit:
            db.session.commit()
        return [r.to_dict() for r in created_roles]

    @staticmethod
    def _bump_token_versions(user_ids: list[int] | set[int] | tuple[int, ...]) -> int:
        """批量递增账号 token_version，使已签发的 access/refresh token 立即失效。

        用于角色权限、数据范围、用户角色绑定等 claims 相关信息变更后的权限回收。
        返回受影响账号数。
        """
        ids = [int(uid) for uid in dict.fromkeys(user_ids) if uid is not None]
        if not ids:
            return 0
        return (
            db.session.query(UserAccount)
            .filter(
                UserAccount.id.in_(ids),
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
            .update(
                {UserAccount.token_version: UserAccount.token_version + 1},
                synchronize_session=False,
            )
        )

    @staticmethod
    def _role_member_user_ids(role_id: int) -> list[int]:
        rows = db.session.scalars(
            select(UserRole.user_id).where(UserRole.role_id == role_id)
        ).all()
        return [int(uid) for uid in rows]

    @staticmethod
    def _build_claims(user: UserAccount) -> dict[str, Any]:
        role_rows = db.session.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.user_id == user.id,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).all()
        role_codes = [r.role_code for r in role_rows]
        role_ids = [r.id for r in role_rows]

        perm_codes: set[str] = set()
        if user.is_super_admin:
            perm_codes.add("*")
        elif role_ids:
            perms = db.session.scalars(
                select(Permission.perm_code)
                .join(RolePermission, RolePermission.permission_id == Permission.id)
                .where(
                    RolePermission.role_id.in_(role_ids),
                )
            ).all()
            perm_codes.update(perms)

        shop_ids: list[int] = []
        if user.employee_id is not None:
            today = today_business()
            shop_ids = list(
                db.session.scalars(
                    select(EmployeeShopCharge.shop_id).where(
                        EmployeeShopCharge.employee_id == user.employee_id,
                        EmployeeShopCharge.is_valid == 1,
                        EmployeeShopCharge.deleted_at == DELETED_AT_ZERO,
                        EmployeeShopCharge.start_date <= today,
                        (EmployeeShopCharge.end_date.is_(None))
                        | (EmployeeShopCharge.end_date >= today),
                    )
                ).all()
            )

        effective_scope = (
            DataScope.COMPANY.value
            if user.is_super_admin
            else merge_data_scopes([user.data_scope, *[r.data_scope for r in role_rows]])
        )

        return {
            "employee_id": user.employee_id,
            "username": user.username,
            "roles": role_codes,
            "permissions": sorted(perm_codes),
            "data_scope": effective_scope,
            "shop_ids": shop_ids,
            "is_super_admin": bool(user.is_super_admin),
            "token_version": int(user.token_version or 1),
        }

    @classmethod
    def verify_active_session(
        cls, *, user_id: int, token_version: int | None
    ) -> dict[str, Any]:
        """Verify user, lock status and linked employee, then return fresh claims."""
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.status == 1,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise AuthError("账号不存在或已停用，请重新登录")
        if user.locked_until is not None and user.locked_until > datetime.now().replace(microsecond=0):
            raise AuthError("账号已被临时锁定，请稍后再试或联系管理员解锁")
        if token_version is None or int(user.token_version or 1) != int(token_version):
            raise AuthError("登录状态已失效（密码或账号状态已变更），请重新登录")
        if user.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == user.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is not None and emp.status != 1:
                raise AuthError("关联员工已离职，账号已禁止访问")
        return cls._build_claims(user)

    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCK_MINUTES = 15

    # IP 限流的进程内兜底存储（无 Redis 时使用；多 worker 不共享，仅单进程近似防护）
    _ip_fail_mem: dict[str, tuple[int, float]] = {}
    _ip_lock_mem: dict[str, float] = {}

    @classmethod
    def _ip_limit_settings(cls) -> tuple[bool, int, int, int]:
        """返回 (是否启用, 窗口最大失败数, 窗口秒数, 锁定秒数)。"""
        try:
            cfg = current_app.config
            return (
                bool(cfg.get("LOGIN_IP_LIMIT_ENABLED", True)),
                int(cfg.get("LOGIN_IP_MAX_FAILURES", 50)),
                int(cfg.get("LOGIN_IP_WINDOW_SECONDS", 600)),
                int(cfg.get("LOGIN_IP_LOCK_SECONDS", 900)),
            )
        except RuntimeError:
            # 无应用上下文（离线脚本）时不启用 IP 限流
            return False, 50, 600, 900

    @classmethod
    def _ip_is_locked(cls, ip: str) -> bool:
        if not ip:
            return False
        client = redis_client.client
        if client is not None:
            try:
                return bool(client.exists(f"login:ip:lock:{ip}"))
            except Exception:
                pass  # Redis 异常时降级到进程内判断
        expire_at = cls._ip_lock_mem.get(ip)
        if expire_at is None:
            return False
        if expire_at <= time.time():
            cls._ip_lock_mem.pop(ip, None)
            return False
        return True

    @classmethod
    def _register_ip_failure(cls, ip: str) -> tuple[int, bool]:
        """累计一次 IP 登录失败，返回 (当前窗口计数, 本次是否触发锁定)。

        登录成功不清除计数，避免“撞中一次正确密码”就清空暴力尝试记录。
        未启用或无 IP 时返回 (0, False)。
        """
        enabled, max_fail, window, lock_seconds = cls._ip_limit_settings()
        if not enabled or not ip:
            return 0, False

        client = redis_client.client
        if client is not None:
            try:
                fail_key = f"login:ip:fail:{ip}"
                count = int(client.incr(fail_key))
                if count == 1:
                    client.expire(fail_key, window)
                locked = count >= max_fail
                if locked:
                    client.set(f"login:ip:lock:{ip}", "1", ex=lock_seconds)
                    client.delete(fail_key)
                return count, locked
            except Exception:
                pass  # Redis 异常时降级到进程内计数

        now = time.time()
        count, window_start = cls._ip_fail_mem.get(ip, (0, now))
        if now - window_start >= window:
            count, window_start = 0, now
        count += 1
        locked = count >= max_fail
        if locked:
            cls._ip_lock_mem[ip] = now + lock_seconds
            cls._ip_fail_mem.pop(ip, None)
        else:
            cls._ip_fail_mem[ip] = (count, window_start)
        return count, locked

    @classmethod
    def login(
        cls, *, username: str, password: str, client_ip: str | None = None
    ) -> dict[str, Any]:
        generic_auth_err = "用户名或密码错误"
        ip = (client_ip or "").strip()
        ip_enabled = cls._ip_limit_settings()[0]
        if ip_enabled and cls._ip_is_locked(ip):
            cls.record_audit(
                module="auth",
                action="login_ip_blocked",
                detail={"ip": ip, "username": username},
                commit=True,
            )
            raise AuthError("该网络环境连续登录失败次数过多，请稍后再试或联系管理员")

        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.username == username,
                UserAccount.status == 1,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            _, ip_locked = cls._register_ip_failure(ip)
            if ip_locked:
                cls.record_audit(
                    module="auth",
                    action="login_ip_locked",
                    detail={"ip": ip, "username": username},
                    commit=True,
                )
            raise AuthError(generic_auth_err)

        now = datetime.now().replace(microsecond=0)
        if user.locked_until is not None and user.locked_until > now:
            remain_min = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
            raise AuthError(f"连续登录失败次数过多，账号已临时锁定，请约 {remain_min} 分钟后再试")

        if not user.check_password(password):
            _, ip_locked = cls._register_ip_failure(ip)
            fails = int(user.failed_login_count or 0) + 1
            user.failed_login_count = fails
            if fails >= cls.LOGIN_MAX_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=cls.LOGIN_LOCK_MINUTES)
                user.failed_login_count = 0
                cls.record_audit(
                    operator_id=user.employee_id,
                    module="auth",
                    action="login_locked",
                    biz_id=user.id,
                    detail={"username": user.username, "lock_minutes": cls.LOGIN_LOCK_MINUTES},
                )
            if ip_locked:
                cls.record_audit(
                    operator_id=user.employee_id,
                    module="auth",
                    action="login_ip_locked",
                    biz_id=user.id,
                    detail={
                        "ip": ip,
                        "username": user.username,
                        "max_failures": cls._ip_limit_settings()[1],
                    },
                )
            db.session.commit()
            if fails >= cls.LOGIN_MAX_ATTEMPTS:
                raise AuthError(
                    f"连续登录失败 {cls.LOGIN_MAX_ATTEMPTS} 次，账号已锁定 {cls.LOGIN_LOCK_MINUTES} 分钟"
                )
            raise AuthError(generic_auth_err)

        if user.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == user.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is not None and emp.status != 1:
                raise AuthError("该员工已离职，账号已禁止登录")

        user.failed_login_count = 0
        user.locked_until = None
        user.last_login_at = now
        cls.record_audit(
            operator_id=user.employee_id,
            module="auth",
            action="login",
            biz_id=user.id,
        )
        db.session.commit()

        claims = cls._build_claims(user)
        identity = str(user.id)
        access_token = create_access_token(identity=identity, additional_claims=claims)
        refresh_token = create_refresh_token(identity=identity, additional_claims=claims)
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "user": {
                "id": user.id,
                "username": user.username,
                "employee_id": user.employee_id,
                "roles": claims["roles"],
                "permissions": claims["permissions"],
                "data_scope": claims["data_scope"],
                "shop_ids": claims["shop_ids"],
                "is_super_admin": bool(user.is_super_admin),
            },
        }

    @classmethod
    def refresh(
        cls,
        *,
        user_id: int,
        token_claims: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.status == 1,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise AuthError("用户不存在或已禁用")
        if user.locked_until is not None and user.locked_until > datetime.now().replace(microsecond=0):
            raise AuthError("账号已被临时锁定，请稍后再试")

        if token_claims is not None:
            token_tv = token_claims.get("token_version")
            current_tv = int(user.token_version or 1)
            if token_tv is None or int(token_tv) != current_tv:
                raise AuthError("登录状态已失效，请重新登录")

        if user.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == user.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is not None and emp.status != 1:
                raise AuthError("该员工已离职，登录状态已失效")

        claims = cls._build_claims(user)
        access_token = create_access_token(identity=str(user.id), additional_claims=claims)
        return {"access_token": access_token}

    @classmethod
    def change_own_password(
        cls,
        *,
        user_id: int,
        payload: ChangePasswordSchema,
    ) -> dict[str, Any]:
        """Allow an authenticated user to change their own password, revoking other sessions."""
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.status == 1,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise NotFoundError("账号不存在")
        if not user.check_password(payload.old_password):
            raise BusinessError("原密码不正确")
        if payload.old_password == payload.new_password:
            raise BusinessError("新密码不能与原密码相同")
        user.set_password(payload.new_password)
        user.token_version = int(user.token_version or 1) + 1
        cls.record_audit(
            operator_id=user.employee_id,
            module="auth",
            action="change_password",
            biz_id=user.id,
            detail={"username": user.username},
        )
        db.session.commit()
        claims = cls._build_claims(user)
        return {
            "access_token": create_access_token(identity=str(user.id), additional_claims=claims),
            "refresh_token": create_refresh_token(identity=str(user.id), additional_claims=claims),
        }

    # --- RBAC User / Role / Permission CRUD ---

    @classmethod
    def create_user(cls, *, payload: UserCreateSchema) -> dict[str, Any]:
        if payload.is_super_admin and not get_context().is_super_admin:
            raise PermissionDeniedError("仅超级管理员可创建超级管理员账号")
        exists = db.session.scalars(
            select(UserAccount).where(
                UserAccount.username == payload.username,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if exists is not None:
            raise ConflictError(f"用户名 {payload.username} 已存在")

        unique_role_ids = sorted(set(payload.role_ids))
        if unique_role_ids:
            valid_roles = set(
                db.session.scalars(
                    select(Role.id).where(
                        Role.id.in_(unique_role_ids),
                        Role.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            )
            if len(valid_roles) != len(unique_role_ids):
                raise NotFoundError("所选角色不存在或不属于当前公司")

        if payload.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == payload.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is None:
                raise NotFoundError("关联员工不存在或已删除")
            if int(emp.status or 0) != 1:
                raise BusinessError("该员工已离职，无法绑定登录账号")

        user = UserAccount(
            username=payload.username,
            employee_id=payload.employee_id,
            data_scope=payload.data_scope.value,
            is_super_admin=payload.is_super_admin,
            status=1,
            token_version=1,
        )
        user.set_password(payload.password)
        db.session.add(user)
        db.session.flush()

        for role_id in unique_role_ids:
            db.session.add(UserRole(user_id=user.id, role_id=role_id))
        cls.record_audit(
            module="auth",
            action="create_user",
            biz_id=user.id,
            detail={
                "username": user.username,
                "data_scope": user.data_scope,
                "role_ids": unique_role_ids,
            },
        )
        db.session.commit()
        return user.to_dict(exclude={"password_hash"})

    @staticmethod
    def list_users() -> list[dict[str, Any]]:
        rows = db.session.scalars(
            select(UserAccount)
            .where(
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(UserAccount.id.desc())
        ).all()
        user_ids = [r.id for r in rows]
        role_map: dict[int, list[int]] = {uid: [] for uid in user_ids}
        if user_ids:
            for uid, rid in db.session.execute(
                select(UserRole.user_id, UserRole.role_id)
                .join(Role, Role.id == UserRole.role_id)
                .where(
                    UserRole.user_id.in_(user_ids),
                    Role.deleted_at == DELETED_AT_ZERO,
                )
            ).all():
                role_map.setdefault(int(uid), []).append(int(rid))
        now = datetime.now().replace(microsecond=0)
        result = []
        for r in rows:
            d = r.to_dict(exclude={"password_hash"})
            d["role_ids"] = role_map.get(r.id, [])
            d["is_locked"] = bool(r.locked_until is not None and r.locked_until > now)
            result.append(d)
        return result

    @classmethod
    def update_user(
        cls, *, user_id: int, payload: UserUpdateSchema
    ) -> dict[str, Any]:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise NotFoundError("账号不存在")
        if user.is_super_admin and not get_context().is_super_admin:
            raise PermissionDeniedError("仅超级管理员可修改超级管理员账号")
        if user.is_super_admin and payload.status == 0:
            active_admins = int(
                db.session.scalar(
                    select(func.count(UserAccount.id)).where(
                        UserAccount.is_super_admin == 1,
                        UserAccount.status == 1,
                        UserAccount.deleted_at == DELETED_AT_ZERO,
                    )
                )
                or 0
            )
            if active_admins <= 1:
                raise BusinessError("不能停用最后一个超级管理员账号")

        bump_version = False
        if "employee_id" in payload.model_fields_set:
            if payload.employee_id is None:
                if user.employee_id is not None:
                    user.employee_id = None
                    bump_version = True
            else:
                emp = db.session.scalars(
                    select(Employee).where(
                        Employee.id == payload.employee_id,
                        Employee.deleted_at == DELETED_AT_ZERO,
                    )
                ).first()
                if emp is None:
                    raise NotFoundError("关联员工不存在或已删除")
                if int(emp.status or 0) != 1:
                    raise BusinessError("该员工已离职，无法绑定登录账号")
                if user.employee_id != payload.employee_id:
                    user.employee_id = payload.employee_id
                    bump_version = True
        if payload.data_scope is not None:
            if user.data_scope != payload.data_scope.value:
                user.data_scope = payload.data_scope.value
                bump_version = True
        if payload.status is not None:
            if payload.status == 0 and user.status != 0:
                bump_version = True
            user.status = payload.status
        if payload.new_password:
            user.set_password(payload.new_password)
            user.failed_login_count = 0
            user.locked_until = None
            bump_version = True
        if bump_version:
            user.token_version = int(user.token_version or 1) + 1

        cls.record_audit(
            module="auth",
            action="update_user",
            biz_id=user.id,
            detail={
                "username": user.username,
                "status": user.status,
                "data_scope": user.data_scope,
                "password_reset": bool(payload.new_password),
            },
        )
        db.session.commit()
        d = user.to_dict(exclude={"password_hash"})
        d["is_locked"] = bool(
            user.locked_until is not None and user.locked_until > datetime.now().replace(microsecond=0)
        )
        return d

    @classmethod
    def unlock_user(cls, *, user_id: int) -> dict[str, Any]:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise NotFoundError("账号不存在")
        user.failed_login_count = 0
        user.locked_until = None
        cls.record_audit(
            module="auth",
            action="unlock_user",
            biz_id=user.id,
            detail={"username": user.username},
        )
        db.session.commit()
        d = user.to_dict(exclude={"password_hash"})
        d["is_locked"] = False
        return d

    @classmethod
    def logout(cls, *, user_id: int) -> None:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            return
        user.token_version = int(user.token_version or 1) + 1
        cls.record_audit(
            operator_id=user.employee_id,
            module="auth",
            action="logout",
            biz_id=user.id,
            detail={"username": user.username},
        )
        db.session.commit()

    @classmethod
    def delete_user(cls, *, user_id: int) -> None:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise NotFoundError("账号不存在")
        if user.is_super_admin:
            if not get_context().is_super_admin:
                raise PermissionDeniedError("仅超级管理员可删除超级管理员账号")
            active_admins = int(
                db.session.scalar(
                    select(func.count(UserAccount.id)).where(
                        UserAccount.is_super_admin == 1,
                        UserAccount.status == 1,
                        UserAccount.deleted_at == DELETED_AT_ZERO,
                    )
                )
                or 0
            )
            if active_admins <= 1:
                raise BusinessError("不能删除最后一个超级管理员账号")
        user.status = 0
        user.token_version = int(user.token_version or 1) + 1
        user.soft_delete()
        cls.record_audit(
            module="auth",
            action="delete_user",
            biz_id=user.id,
            detail={"username": user.username},
        )
        db.session.commit()

    @staticmethod
    def create_role(*, payload: RoleCreateSchema) -> dict[str, Any]:
        exists = db.session.scalars(
            select(Role).where(
                Role.role_code == payload.role_code,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if exists is not None:
            raise ConflictError(f"角色编码 {payload.role_code} 已存在")
        role = Role(
            role_code=payload.role_code,
            role_name=payload.role_name,
            data_scope=payload.data_scope.value,
            remark=payload.remark,
        )
        db.session.add(role)
        db.session.commit()
        return role.to_dict()

    @staticmethod
    def list_roles() -> list[dict[str, Any]]:
        rows = db.session.scalars(
            select(Role).where(Role.deleted_at == DELETED_AT_ZERO)
        ).all()
        role_ids = [r.id for r in rows]
        perm_map: dict[int, list[int]] = {rid: [] for rid in role_ids}
        if role_ids:
            for rid, pid in db.session.execute(
                select(RolePermission.role_id, RolePermission.permission_id).where(
                    RolePermission.role_id.in_(role_ids)
                )
            ).all():
                perm_map.setdefault(int(rid), []).append(int(pid))
        result = []
        for r in rows:
            d = r.to_dict()
            d["permission_ids"] = perm_map.get(r.id, [])
            result.append(d)
        return result

    @staticmethod
    def update_role(
        *, role_id: int, payload: RoleUpdateSchema
    ) -> dict[str, Any]:
        role = db.session.scalars(
            select(Role).where(
                Role.id == role_id,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if role is None:
            raise NotFoundError("角色不存在")
        if payload.role_name is not None:
            role.role_name = payload.role_name
        if payload.data_scope is not None:
            role.data_scope = payload.data_scope.value
        if payload.remark is not None:
            role.remark = payload.remark
        # 数据范围变化会写入 access token claims，需让该角色成员旧 token 立即失效
        if payload.data_scope is not None:
            AuthService._bump_token_versions(AuthService._role_member_user_ids(role_id))
        db.session.commit()
        return role.to_dict()

    @classmethod
    def delete_role(cls, *, role_id: int) -> None:
        role = db.session.scalars(
            select(Role).where(
                Role.id == role_id,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if role is None:
            raise NotFoundError("角色不存在")
        affected_user_ids = cls._role_member_user_ids(role_id)
        db.session.execute(delete(UserRole).where(UserRole.role_id == role_id))
        role.soft_delete()
        cls._bump_token_versions(affected_user_ids)
        cls.record_audit(
            module="auth",
            action="delete_role",
            biz_id=role.id,
            detail={"role_code": role.role_code, "affected_users": len(affected_user_ids)},
        )
        db.session.commit()

    @staticmethod
    def create_permission(*, payload: PermissionCreateSchema) -> dict[str, Any]:
        exists = db.session.scalars(
            select(Permission).where(Permission.perm_code == payload.perm_code)
        ).first()
        if exists is not None:
            raise ConflictError(f"权限码 {payload.perm_code} 已存在")
        perm = Permission(**payload.model_dump())
        db.session.add(perm)
        db.session.commit()
        return perm.to_dict()

    @classmethod
    def list_permissions(cls) -> list[dict[str, Any]]:
        cls.ensure_builtin_permissions(commit=True)
        rows = db.session.scalars(select(Permission).order_by(Permission.id.asc())).all()
        return [r.to_dict() for r in rows]

    @classmethod
    def assign_user_roles(
        cls, *, user_id: int, role_ids: list[int]
    ) -> dict[str, Any]:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise NotFoundError("账号不存在")
        if user.is_super_admin and not get_context().is_super_admin:
            raise PermissionDeniedError("仅超级管理员可调整超级管理员角色")
        unique_ids = sorted(set(role_ids))
        if unique_ids:
            valid_ids = set(
                db.session.scalars(
                    select(Role.id).where(
                        Role.id.in_(unique_ids),
                        Role.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            )
            if len(valid_ids) != len(unique_ids):
                raise NotFoundError("部分角色不存在或不属于当前公司")
        db.session.execute(
            delete(UserRole).where(
                UserRole.user_id == user_id
            )
        )
        for rid in unique_ids:
            db.session.add(UserRole(user_id=user_id, role_id=rid))
        cls.record_audit(
            module="auth",
            action="assign_user_roles",
            biz_id=user.id,
            detail={"username": user.username, "role_ids": unique_ids},
        )
        # 角色绑定变更后立即作废旧 token，避免被撤销角色的用户在 access token 有效期内仍持旧权限
        cls._bump_token_versions([user_id])
        db.session.commit()
        return {"user_id": user_id, "role_ids": unique_ids}

    @classmethod
    def assign_role_permissions(
        cls, *, role_id: int, permission_ids: list[int]
    ) -> dict[str, Any]:
        role = db.session.scalars(
            select(Role).where(
                Role.id == role_id,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if role is None:
            raise NotFoundError("角色不存在")
        unique_ids = sorted(set(permission_ids))
        if unique_ids:
            valid_pids = set(
                db.session.scalars(
                    select(Permission.id).where(Permission.id.in_(unique_ids))
                ).all()
            )
            if len(valid_pids) != len(unique_ids):
                raise NotFoundError("部分权限码不存在")
        db.session.execute(
            delete(RolePermission).where(
                RolePermission.role_id == role_id,
            )
        )
        for pid in unique_ids:
            db.session.add(
                RolePermission(role_id=role_id, permission_id=pid)
            )
        cls.record_audit(
            module="auth",
            action="assign_role_permissions",
            biz_id=role.id,
            detail={"role_code": role.role_code, "permission_count": len(unique_ids)},
        )
        # 权限码变更（含降权）后批量作废该角色成员的旧 token
        cls._bump_token_versions(cls._role_member_user_ids(role_id))
        db.session.commit()
        return {"role_id": role_id, "permission_ids": unique_ids}

    @staticmethod
    def list_audit_logs(
        *, query: AuditLogQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        from app.utils.query_util import escape_like

        stmt = select(AuditLog).where()
        if query.module:
            stmt = stmt.where(AuditLog.module == query.module)
        if query.action:
            stmt = stmt.where(AuditLog.action.ilike(escape_like(query.action), escape="\\"))
        if query.biz_id:
            stmt = stmt.where(AuditLog.biz_id == query.biz_id)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = list(
            db.session.scalars(
                stmt.order_by(AuditLog.id.desc()).offset(offset).limit(query.page_size)
            ).all()
        )
        emp_ids = {int(r.operator_id) for r in rows if r.operator_id is not None}
        emp_name_map: dict[int, str] = {}
        emp_username_map: dict[int, str] = {}
        if emp_ids:
            for eid, name in db.session.execute(
                select(Employee.id, Employee.name).where(Employee.id.in_(emp_ids))
            ).all():
                emp_name_map[int(eid)] = str(name or "")
            for eid, uname in db.session.execute(
                select(UserAccount.employee_id, UserAccount.username).where(
                    UserAccount.employee_id.in_(emp_ids),
                    UserAccount.deleted_at == DELETED_AT_ZERO,
                )
            ).all():
                if eid is not None and int(eid) not in emp_username_map:
                    emp_username_map[int(eid)] = str(uname or "")

        items = []
        for r in rows:
            d = r.to_dict()
            op_id = int(r.operator_id) if r.operator_id is not None else None
            if op_id is not None:
                d["operator_name"] = emp_name_map.get(op_id, f"员工 #{op_id}")
                d["operator_username"] = emp_username_map.get(op_id, "")
            else:
                parsed: dict[str, Any] = {}
                if r.detail_json:
                    try:
                        loaded = json.loads(r.detail_json)
                        if isinstance(loaded, dict):
                            parsed = loaded
                    except Exception:
                        parsed = {}
                raw_op = parsed.get("operator_username")
                op_uname = raw_op.strip() if isinstance(raw_op, str) else ""
                if parsed.get("bootstrap") or op_uname == "bootstrap":
                    d["operator_username"] = "bootstrap"
                    d["operator_name"] = "系统初始化引导"
                elif op_uname:
                    d["operator_username"] = op_uname
                    d["operator_name"] = f"管理员({op_uname})"
                else:
                    detail_user = str(parsed.get("username") or "").strip()
                    d["operator_username"] = detail_user
                    d["operator_name"] = f"管理员({detail_user})" if detail_user else "系统 / 未绑定账号"
            items.append(d)
        return items, total

    @staticmethod
    def apply_data_scope_filter(
        stmt: Select[Any],
        *,
        ctx: RequestContext,
        employee_col: Any = None,
        shop_col: Any = None,
    ) -> Select[Any]:
        """Apply row-level data permission filtering (SELF / SHOP / COMPANY).

        Fail closed: if the caller forgot to pass the column a SELF/SHOP user must be
        filtered by, return an empty result instead of the whole tenant's data.
        """
        if ctx.is_super_admin or ctx.data_scope == DataScope.COMPANY.value:
            return stmt
        if ctx.data_scope == DataScope.SHOP.value:
            if shop_col is None:
                return stmt.where(false())
            if not ctx.shop_ids:
                return stmt.where(shop_col == -1)
            return stmt.where(shop_col.in_(ctx.shop_ids))
        if ctx.data_scope == DataScope.SELF.value:
            if employee_col is None:
                return stmt.where(false())
            if ctx.employee_id is None:
                return stmt.where(employee_col == -1)
            return stmt.where(employee_col == ctx.employee_id)
        # 未知数据范围一律拒绝，避免新增范围时悄悄放开全量数据
        return stmt.where(false())

    @staticmethod
    def assert_record_in_scope(
        *,
        ctx: RequestContext,
        employee_id: int | None = None,
        shop_id: int | None = None,
    ) -> None:
        """Prevent horizontal IDOR on single-record detail/mutation endpoints."""
        if ctx.is_super_admin or ctx.data_scope == DataScope.COMPANY.value:
            return
        if ctx.data_scope == DataScope.SHOP.value:
            if shop_id is None or shop_id not in ctx.shop_ids:
                raise PermissionDeniedError("无权访问非负责店铺的业务单据")
            return
        if ctx.data_scope == DataScope.SELF.value:
            if ctx.employee_id is None or employee_id != ctx.employee_id:
                raise PermissionDeniedError("无权访问非本人归属的业务单据")
            return
        raise PermissionDeniedError("未知的数据权限范围，已拒绝访问")
