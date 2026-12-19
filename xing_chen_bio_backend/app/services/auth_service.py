"""Authentication, RBAC management, audit logging, and row-level data-scope filtering."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from flask import has_request_context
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
from app.extensions import db
from app.models.auth import AuditLog, Permission, Role, RolePermission, UserAccount, UserRole
from app.models.org import Company, Employee, EmployeeShopCharge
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
        company_id: int,
        operator_id: int | None = None,
        module: str,
        action: str,
        biz_id: str | int = "",
        detail: dict[str, Any] | None = None,
        commit: bool = False,
    ) -> AuditLog:
        resolved_op = operator_id
        if resolved_op is None and has_request_context():
            resolved_op = get_employee_id()
        trace_id = get_trace_id() if has_request_context() else ""
        log = AuditLog(
            company_id=company_id,
            operator_id=resolved_op,
            module=module,
            action=action,
            biz_id=str(biz_id),
            trace_id=trace_id,
            detail_json=json.dumps(detail, ensure_ascii=False, default=str) if detail else None,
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
    def seed_preset_roles(cls, *, company_id: int, commit: bool = True) -> list[dict[str, Any]]:
        """Idempotently seed preset trading-company roles (sales/shop_manager/purchaser/warehouse/finance)."""
        perm_map = cls.ensure_builtin_permissions(commit=False)
        existing_roles = {
            r.role_code: r
            for r in db.session.scalars(
                select(Role).where(
                    Role.company_id == company_id,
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
                company_id=company_id,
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
                            company_id=company_id,
                            role_id=role.id,
                            permission_id=perm.id,
                        )
                    )
            created_roles.append(role)
        if commit:
            db.session.commit()
        return [r.to_dict() for r in created_roles]

    @classmethod
    def bootstrap_company_admin(
        cls,
        *,
        company_code: str,
        company_name: str,
        username: str,
        password: str,
        employee_name: str = "系统管理员",
    ) -> dict[str, Any]:
        existing = db.session.scalars(
            select(Company).where(
                Company.company_code == company_code,
                Company.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if existing is not None:
            raise ConflictError(f"公司编码 {company_code} 已存在")

        company = Company(
            company_code=company_code,
            company_name=company_name,
            short_name=company_name[:100],
            status=1,
        )
        db.session.add(company)
        db.session.flush()

        employee = Employee(company_id=company.id, name=employee_name, status=1)
        db.session.add(employee)
        db.session.flush()

        user = UserAccount(
            company_id=company.id,
            username=username,
            employee_id=employee.id,
            is_super_admin=1,
            data_scope=DataScope.COMPANY.value,
            status=1,
            token_version=1,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        cls.seed_preset_roles(company_id=company.id, commit=False)
        db.session.commit()

        return {
            "company": company.to_dict(),
            "employee": employee.to_dict(),
            "user": user.to_dict(exclude={"password_hash"}),
        }

    @staticmethod
    def _build_claims(user: UserAccount) -> dict[str, Any]:
        role_rows = db.session.scalars(
            select(Role)
            .join(UserRole, UserRole.role_id == Role.id)
            .where(
                UserRole.company_id == user.company_id,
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
                    RolePermission.company_id == user.company_id,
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
                        EmployeeShopCharge.company_id == user.company_id,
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
            "company_id": user.company_id,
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
        """Verify user, company, lock status & linked employee are active and token_version matches."""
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
        company = db.session.scalars(
            select(Company).where(
                Company.id == user.company_id,
                Company.status == 1,
                Company.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if company is None:
            raise AuthError("公司账号已停用或不存在")
        if user.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == user.employee_id,
                    Employee.company_id == user.company_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is not None and emp.status != 1:
                raise AuthError("关联员工已离职，账号已禁止访问")
        return cls._build_claims(user)

    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCK_MINUTES = 15

    @classmethod
    def login(cls, *, company_code: str, username: str, password: str) -> dict[str, Any]:
        # 统一错误提示，防止枚举公司编码或用户名
        generic_auth_err = "公司编码、用户名或密码错误"
        company = db.session.scalars(
            select(Company).where(
                Company.company_code == company_code,
                Company.status == 1,
                Company.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if company is None:
            raise AuthError(generic_auth_err)

        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.company_id == company.id,
                UserAccount.username == username,
                UserAccount.status == 1,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if user is None:
            raise AuthError(generic_auth_err)

        now = datetime.now().replace(microsecond=0)
        if user.locked_until is not None and user.locked_until > now:
            remain_min = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
            raise AuthError(f"连续登录失败次数过多，账号已临时锁定，请约 {remain_min} 分钟后再试")

        if not user.check_password(password):
            fails = int(user.failed_login_count or 0) + 1
            user.failed_login_count = fails
            if fails >= cls.LOGIN_MAX_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=cls.LOGIN_LOCK_MINUTES)
                user.failed_login_count = 0
                cls.record_audit(
                    company_id=company.id,
                    operator_id=user.employee_id,
                    module="auth",
                    action="login_locked",
                    biz_id=user.id,
                    detail={"username": user.username, "lock_minutes": cls.LOGIN_LOCK_MINUTES},
                )
                db.session.commit()
                raise AuthError(
                    f"连续登录失败 {cls.LOGIN_MAX_ATTEMPTS} 次，账号已锁定 {cls.LOGIN_LOCK_MINUTES} 分钟"
                )
            db.session.commit()
            raise AuthError(generic_auth_err)

        if user.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == user.employee_id,
                    Employee.company_id == company.id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is not None and emp.status != 1:
                raise AuthError("该员工已离职，账号已禁止登录")

        user.failed_login_count = 0
        user.locked_until = None
        user.last_login_at = now
        cls.record_audit(
            company_id=company.id,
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
                "company_id": user.company_id,
                "company_code": company.company_code,
                "company_name": company.company_name,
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

        company = db.session.scalars(
            select(Company).where(
                Company.id == user.company_id,
                Company.status == 1,
                Company.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if company is None:
            raise AuthError("公司账号已停用")

        if token_claims is not None:
            token_tv = token_claims.get("token_version")
            current_tv = int(user.token_version or 1)
            if token_tv is None or int(token_tv) != current_tv:
                raise AuthError("登录状态已失效，请重新登录")

        if user.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == user.employee_id,
                    Employee.company_id == user.company_id,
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
        company_id: int,
        user_id: int,
        payload: ChangePasswordSchema,
    ) -> dict[str, Any]:
        """Allow an authenticated user to change their own password, revoking other sessions."""
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.company_id == company_id,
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
            company_id=company_id,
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
    def create_user(cls, *, company_id: int, payload: UserCreateSchema) -> dict[str, Any]:
        if payload.is_super_admin and not get_context().is_super_admin:
            raise PermissionDeniedError("仅超级管理员可创建超级管理员账号")
        exists = db.session.scalars(
            select(UserAccount).where(
                UserAccount.company_id == company_id,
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
                        Role.company_id == company_id,
                        Role.id.in_(unique_role_ids),
                        Role.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            )
            if len(valid_roles) != len(unique_role_ids):
                raise NotFoundError("所选角色不存在或不属于当前公司")

        if payload.employee_id is not None:
            emp_exists = db.session.scalar(
                select(Employee.id).where(
                    Employee.id == payload.employee_id,
                    Employee.company_id == company_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            )
            if emp_exists is None:
                raise NotFoundError("关联员工不存在或不属于当前公司")

        user = UserAccount(
            company_id=company_id,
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
            db.session.add(UserRole(company_id=company_id, user_id=user.id, role_id=role_id))
        cls.record_audit(
            company_id=company_id,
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
    def list_users(*, company_id: int) -> list[dict[str, Any]]:
        rows = db.session.scalars(
            select(UserAccount)
            .where(
                UserAccount.company_id == company_id,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
            .order_by(UserAccount.id.desc())
        ).all()
        user_ids = [r.id for r in rows]
        role_map: dict[int, list[int]] = {uid: [] for uid in user_ids}
        if user_ids:
            for uid, rid in db.session.execute(
                select(UserRole.user_id, UserRole.role_id).where(
                    UserRole.company_id == company_id,
                    UserRole.user_id.in_(user_ids),
                )
            ).all():
                role_map.setdefault(int(uid), []).append(int(rid))
        result = []
        for r in rows:
            d = r.to_dict(exclude={"password_hash"})
            d["role_ids"] = role_map.get(r.id, [])
            result.append(d)
        return result

    @classmethod
    def update_user(
        cls, *, company_id: int, user_id: int, payload: UserUpdateSchema
    ) -> dict[str, Any]:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.company_id == company_id,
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
                        UserAccount.company_id == company_id,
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
        if payload.employee_id is not None:
            emp_exists = db.session.scalar(
                select(Employee.id).where(
                    Employee.id == payload.employee_id,
                    Employee.company_id == company_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            )
            if emp_exists is None:
                raise NotFoundError("关联员工不存在或不属于当前公司")
            user.employee_id = payload.employee_id
        if payload.data_scope is not None:
            user.data_scope = payload.data_scope.value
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
            company_id=company_id,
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
        return user.to_dict(exclude={"password_hash"})

    @classmethod
    def delete_user(cls, *, company_id: int, user_id: int) -> None:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.company_id == company_id,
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
                        UserAccount.company_id == company_id,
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
            company_id=company_id,
            module="auth",
            action="delete_user",
            biz_id=user.id,
            detail={"username": user.username},
        )
        db.session.commit()

    @staticmethod
    def create_role(*, company_id: int, payload: RoleCreateSchema) -> dict[str, Any]:
        exists = db.session.scalars(
            select(Role).where(
                Role.company_id == company_id,
                Role.role_code == payload.role_code,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if exists is not None:
            raise ConflictError(f"角色编码 {payload.role_code} 已存在")
        role = Role(
            company_id=company_id,
            role_code=payload.role_code,
            role_name=payload.role_name,
            data_scope=payload.data_scope.value,
            remark=payload.remark,
        )
        db.session.add(role)
        db.session.commit()
        return role.to_dict()

    @staticmethod
    def list_roles(*, company_id: int) -> list[dict[str, Any]]:
        rows = db.session.scalars(
            select(Role).where(Role.company_id == company_id, Role.deleted_at == DELETED_AT_ZERO)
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
        *, company_id: int, role_id: int, payload: RoleUpdateSchema
    ) -> dict[str, Any]:
        role = db.session.scalars(
            select(Role).where(
                Role.id == role_id,
                Role.company_id == company_id,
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
        db.session.commit()
        return role.to_dict()

    @staticmethod
    def delete_role(*, company_id: int, role_id: int) -> None:
        role = db.session.scalars(
            select(Role).where(
                Role.id == role_id,
                Role.company_id == company_id,
                Role.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if role is None:
            raise NotFoundError("角色不存在")
        role.soft_delete()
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
        cls, *, company_id: int, user_id: int, role_ids: list[int]
    ) -> dict[str, Any]:
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.id == user_id,
                UserAccount.company_id == company_id,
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
                        Role.company_id == company_id,
                        Role.id.in_(unique_ids),
                        Role.deleted_at == DELETED_AT_ZERO,
                    )
                ).all()
            )
            if len(valid_ids) != len(unique_ids):
                raise NotFoundError("部分角色不存在或不属于当前公司")
        db.session.execute(
            delete(UserRole).where(
                UserRole.company_id == company_id, UserRole.user_id == user_id
            )
        )
        for rid in unique_ids:
            db.session.add(UserRole(company_id=company_id, user_id=user_id, role_id=rid))
        cls.record_audit(
            company_id=company_id,
            module="auth",
            action="assign_user_roles",
            biz_id=user.id,
            detail={"username": user.username, "role_ids": unique_ids},
        )
        db.session.commit()
        return {"user_id": user_id, "role_ids": unique_ids}

    @classmethod
    def assign_role_permissions(
        cls, *, company_id: int, role_id: int, permission_ids: list[int]
    ) -> dict[str, Any]:
        role = db.session.scalars(
            select(Role).where(
                Role.id == role_id,
                Role.company_id == company_id,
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
                RolePermission.company_id == company_id,
                RolePermission.role_id == role_id,
            )
        )
        for pid in unique_ids:
            db.session.add(
                RolePermission(company_id=company_id, role_id=role_id, permission_id=pid)
            )
        cls.record_audit(
            company_id=company_id,
            module="auth",
            action="assign_role_permissions",
            biz_id=role.id,
            detail={"role_code": role.role_code, "permission_count": len(unique_ids)},
        )
        db.session.commit()
        return {"role_id": role_id, "permission_ids": unique_ids}

    @staticmethod
    def list_audit_logs(
        *, company_id: int, query: AuditLogQuerySchema
    ) -> tuple[list[dict[str, Any]], int]:
        stmt = select(AuditLog).where(AuditLog.company_id == company_id)
        if query.module:
            stmt = stmt.where(AuditLog.module == query.module)
        if query.action:
            stmt = stmt.where(AuditLog.action == query.action)
        if query.biz_id:
            stmt = stmt.where(AuditLog.biz_id == query.biz_id)
        total = int(db.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        offset = (query.page - 1) * query.page_size
        rows = db.session.scalars(
            stmt.order_by(AuditLog.id.desc()).offset(offset).limit(query.page_size)
        ).all()
        return [r.to_dict() for r in rows], total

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
