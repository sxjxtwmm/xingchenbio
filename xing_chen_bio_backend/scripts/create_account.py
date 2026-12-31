#!/usr/bin/env python3
"""Admin-only CLI to create or reset ERP user accounts with random strong passwords.

Access control:
- Only an active **super administrator** (`is_super_admin = 1`) may run this tool.
- Every normal invocation authenticates an active super admin before listing roles,
  creating accounts, batch-importing CSVs, or resetting passwords, and records the
  verified operator in `auth_audit_log`.
- For a brand-new database with zero active super admins, pass ``--bootstrap`` to
  initialize the very first super-admin account. Once any active super admin exists,
  ``--bootstrap`` is permanently rejected.

Supports both standalone execution and the registered Flask CLI command
``flask create-account``.

Examples (from ``xing_chen_bio_backend/``):

    # 0. First-time bootstrap on an empty DB (only works when 0 super admins exist)
    python3 scripts/create_account.py --bootstrap --username admin --name 管理员

    # 1. Create a role-based account (prompts for super-admin username & password)
    python3 scripts/create_account.py --admin-username admin --username zhangsan --name 张三 --role sales

    # 2. Create another super-admin account (verified by an existing super admin)
    python3 scripts/create_account.py --admin-username admin --username boss --name 老板 --super-admin

    # 3. Reset an existing account to a fresh random password (revokes old sessions)
    python3 scripts/create_account.py --admin-username admin --username zhangsan --reset-password

    # 4. Batch create accounts from CSV and export credentials (chmod 0600)
    python3 scripts/create_account.py --admin-username admin --from-csv accounts.csv --output-csv created_accounts.csv

    # 5. Inside the production Docker container (Mac mini)
    docker exec -it xingchen-api flask create-account --bootstrap --username admin --name 管理员
    docker exec -it xingchen-api flask create-account --admin-username admin --username zhangsan --name 张三 --role sales
"""

from __future__ import annotations

import argparse
import csv
import getpass
import json
import os
import re
import secrets
import sys
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

import click
from flask import Flask
from sqlalchemy import func, select

if TYPE_CHECKING:
    from app.models.auth import UserAccount

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Human-readable unambiguous ASCII character pools (omits 0/O/o and 1/l/I,
# and avoids shell-expanding or quote characters like $ ! ` \ " ').
_UPPER = "ABCDEFGHJKLMNPQRSTUVWXYZ"
_LOWER = "abcdefghijkmnpqrstuvwxyz"
_DIGITS = "23456789"
_SYMBOLS = "@#%&*+-=?"

_TRUTHY = {"1", "true", "yes", "y", "on", "是"}
_FALSY = {"", "0", "false", "no", "n", "off", "否"}
_USERNAME_WS_RE = re.compile(r"\s")


@dataclass(slots=True)
class AccountCredentialResult:
    user_id: int
    username: str
    password: str
    employee_id: int | None
    employee_name: str
    is_super_admin: bool
    roles: list[str]
    data_scope: str
    action: str  # "CREATED" | "RESET"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def generate_random_password(
    *,
    length: int = 16,
    include_symbols: bool = True,
) -> str:
    """Generate a CSPRNG strong password satisfying ``_validate_strong_password``."""
    if length < 8 or length > 128:
        raise ValueError("密码长度必须在 8 到 128 位之间")

    pools = [_UPPER, _LOWER, _DIGITS]
    if include_symbols:
        pools.append(_SYMBOLS)

    chars = [secrets.choice(pool) for pool in pools]
    alphabet = "".join(pools)
    chars.extend(secrets.choice(alphabet) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def has_active_super_admin() -> bool:
    """Return True if at least one active, non-deleted super admin exists."""
    from app.core.constants import DELETED_AT_ZERO
    from app.extensions import db
    from app.models.auth import UserAccount

    count = int(
        db.session.scalar(
            select(func.count(UserAccount.id)).where(
                UserAccount.is_super_admin == 1,
                UserAccount.status == 1,
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        )
        or 0
    )
    return count > 0


def authenticate_super_admin(
    *,
    admin_username: str,
    admin_password: str,
) -> UserAccount:
    """Verify credentials and super-admin privilege before running CLI actions.

    Enforces the same lockout threshold as ``AuthService.login`` and rejects
    disabled accounts, resigned employees, and non-super-admin users.
    """
    from app.core.constants import DELETED_AT_ZERO
    from app.extensions import db
    from app.models.auth import UserAccount
    from app.models.org import Employee
    from app.services.auth_service import AuthService

    username = (admin_username or "").strip()
    password = admin_password or ""
    if not username or not password:
        raise PermissionError("需要超级管理员身份认证，请提供管理员用户名和密码")

    user = db.session.scalars(
        select(UserAccount).where(
            UserAccount.username == username,
            UserAccount.status == 1,
            UserAccount.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if user is None:
        raise PermissionError("管理员认证失败：用户名或密码错误")

    now = datetime.now().replace(microsecond=0)
    if user.locked_until is not None and user.locked_until > now:
        remain_min = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
        raise PermissionError(f"管理员账号已临时锁定，请约 {remain_min} 分钟后再试")

    if not user.check_password(password):
        fails = int(user.failed_login_count or 0) + 1
        user.failed_login_count = fails
        locked = fails >= AuthService.LOGIN_MAX_ATTEMPTS
        if locked:
            user.locked_until = now + timedelta(minutes=AuthService.LOGIN_LOCK_MINUTES)
            user.failed_login_count = 0
        AuthService.record_audit(
            operator_id=user.employee_id,
            module="auth",
            action="cli_admin_auth_locked" if locked else "cli_admin_auth_failed",
            biz_id=user.id,
            detail={"username": user.username, "failed_count": fails},
            commit=False,
        )
        db.session.commit()
        if locked:
            raise PermissionError(
                f"连续认证失败 {AuthService.LOGIN_MAX_ATTEMPTS} 次，管理员账号已锁定 {AuthService.LOGIN_LOCK_MINUTES} 分钟"
            )
        raise PermissionError("管理员认证失败：用户名或密码错误")

    if user.employee_id is not None:
        emp = db.session.scalars(
            select(Employee).where(
                Employee.id == user.employee_id,
                Employee.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if emp is not None and int(emp.status or 0) != 1:
            raise PermissionError("管理员认证失败：关联员工已离职，禁止操作")

    if not user.is_super_admin:
        AuthService.record_audit(
            operator_id=user.employee_id,
            module="auth",
            action="cli_admin_auth_denied",
            biz_id=user.id,
            detail={"username": user.username, "reason": "not_super_admin"},
            commit=False,
        )
        db.session.commit()
        raise PermissionError("权限不足：仅超级管理员可使用创建账号脚本")

    if user.failed_login_count or user.locked_until is not None:
        user.failed_login_count = 0
        user.locked_until = None
        db.session.commit()

    return user


def _verify_operator(
    operator: UserAccount | None,
    *,
    bootstrap: bool = False,
) -> UserAccount | None:
    """Re-verify against the DB that the caller is an active super admin (or valid bootstrap)."""
    from app.core.constants import DELETED_AT_ZERO
    from app.extensions import db
    from app.models.auth import UserAccount
    from app.models.org import Employee

    if bootstrap:
        if has_active_super_admin():
            raise PermissionError(
                "系统已存在超级管理员，禁止使用 --bootstrap；请使用超级管理员账号认证（--admin-username）"
            )
        return None

    if operator is None:
        if not has_active_super_admin():
            raise PermissionError(
                "系统尚未初始化超级管理员，请先使用 --bootstrap --username <管理员名> 初始化首个超级管理员"
            )
        raise PermissionError("权限不足：仅超级管理员可使用创建账号脚本，请先通过管理员身份认证")

    fresh = db.session.scalars(
        select(UserAccount).where(
            UserAccount.id == operator.id,
            UserAccount.status == 1,
            UserAccount.is_super_admin == 1,
            UserAccount.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if fresh is None:
        raise PermissionError("权限不足：仅活跃的超级管理员可执行此操作")

    now = datetime.now().replace(microsecond=0)
    if fresh.locked_until is not None and fresh.locked_until > now:
        raise PermissionError("管理员账号已临时锁定，无法执行操作")

    if fresh.employee_id is not None:
        emp = db.session.scalars(
            select(Employee).where(
                Employee.id == fresh.employee_id,
                Employee.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if emp is not None and int(emp.status or 0) != 1:
            raise PermissionError("管理员关联员工已离职，无法执行操作")

    return fresh


def _normalize_username(raw: str) -> str:
    username = (raw or "").strip()
    if len(username) < 2 or len(username) > 64:
        raise ValueError(f"用户名长度必须在 2 到 64 个字符之间: {raw!r}")
    if _USERNAME_WS_RE.search(username):
        raise ValueError(f"用户名不能包含空白字符: {raw!r}")
    return username


def _normalize_data_scope(raw: str | None) -> str | None:
    if raw is None or not str(raw).strip():
        return None
    from app.core.constants import DataScope

    value = str(raw).strip().upper()
    valid = {scope.value for scope in DataScope}
    if value not in valid:
        raise ValueError(f"无效的数据范围 {raw!r}，可选值: {', '.join(sorted(valid))}")
    return value


def _parse_bool(raw: Any, *, field_name: str = "super_admin") -> bool:
    if isinstance(raw, bool):
        return raw
    text = str(raw or "").strip().lower()
    if text in _TRUTHY:
        return True
    if text in _FALSY:
        return False
    raise ValueError(f"无效的布尔值 {field_name}={raw!r}（支持 1/0/true/false/yes/no）")


def _parse_role_codes(raw: Sequence[str] | str | None) -> list[str]:
    if raw is None:
        return []
    items = [raw] if isinstance(raw, str) else list(raw)
    codes: list[str] = []
    seen: set[str] = set()
    for item in items:
        for part in re.split(r"[,;|]+", str(item or "")):
            code = part.strip()
            if code and code not in seen:
                seen.add(code)
                codes.append(code)
    return codes


def list_available_roles(
    *,
    operator: UserAccount | None,
    seed_roles: bool = True,
) -> list[dict[str, str]]:
    """Return active roles (requires verified super-admin operator)."""
    from app.core.constants import DELETED_AT_ZERO
    from app.extensions import db
    from app.models.auth import Role
    from app.services.auth_service import AuthService

    _verify_operator(operator, bootstrap=False)

    AuthService.ensure_builtin_permissions(commit=False)
    if seed_roles:
        AuthService.seed_preset_roles(commit=False)
    db.session.commit()

    rows = db.session.scalars(
        select(Role)
        .where(Role.deleted_at == DELETED_AT_ZERO)
        .order_by(Role.id.asc())
    ).all()
    return [
        {
            "role_code": r.role_code,
            "role_name": r.role_name,
            "data_scope": r.data_scope,
            "remark": r.remark or "",
        }
        for r in rows
    ]


def _create_or_reset_account_in_tx(
    *,
    operator: UserAccount | None,
    bootstrap: bool = False,
    username: str,
    employee_name: str | None = None,
    phone: str = "",
    employee_id: int | None = None,
    no_employee: bool = False,
    super_admin: bool = False,
    role_codes: Sequence[str] = (),
    data_scope: str | None = None,
    password_length: int = 16,
    include_symbols: bool = True,
    seed_roles: bool = True,
    reset_password: bool = False,
    update_super_admin: bool = False,
) -> AccountCredentialResult:
    """Create or reset one account inside the active SQLAlchemy transaction (no commit)."""
    from app.core.constants import DELETED_AT_ZERO, DataScope
    from app.core.permissions import merge_data_scopes
    from app.extensions import db
    from app.models.auth import Role, UserAccount, UserRole
    from app.models.org import Employee
    from app.services.auth_service import AuthService

    verified_op = _verify_operator(operator, bootstrap=bootstrap)
    if bootstrap:
        if reset_password:
            raise ValueError("--bootstrap 仅用于首次初始化超级管理员，不能与 --reset-password 同时使用")
        super_admin = True

    clean_username = _normalize_username(username)
    clean_roles = _parse_role_codes(role_codes)
    explicit_scope = _normalize_data_scope(data_scope)

    if employee_id is not None and no_employee:
        raise ValueError("--employee-id 与 --no-employee 不能同时使用")

    AuthService.ensure_builtin_permissions(commit=False)
    if seed_roles:
        AuthService.seed_preset_roles(commit=False)

    resolved_roles: list[Role] = []
    if clean_roles:
        role_rows = db.session.scalars(
            select(Role).where(
                Role.deleted_at == DELETED_AT_ZERO,
                Role.role_code.in_(clean_roles),
            )
        ).all()
        by_code = {r.role_code: r for r in role_rows}
        missing = [c for c in clean_roles if c not in by_code]
        if missing:
            available = sorted(
                db.session.scalars(
                    select(Role.role_code).where(Role.deleted_at == DELETED_AT_ZERO)
                ).all()
            )
            raise ValueError(
                f"角色不存在: {', '.join(missing)}（当前可用角色: {', '.join(available) or '无'}）"
            )
        resolved_roles = [by_code[c] for c in clean_roles]

    existing = db.session.scalars(
        select(UserAccount).where(
            UserAccount.username == clean_username,
            UserAccount.deleted_at == DELETED_AT_ZERO,
        )
    ).first()

    raw_password = generate_random_password(
        length=password_length,
        include_symbols=include_symbols,
    )

    op_emp_id = verified_op.employee_id if verified_op is not None else None
    op_meta: dict[str, Any] = {
        "operator_user_id": verified_op.id if verified_op is not None else None,
        "operator_username": verified_op.username if verified_op is not None else "bootstrap",
        "bootstrap": bool(bootstrap),
    }

    if existing is not None:
        if not reset_password:
            raise ValueError(
                f"用户名 '{clean_username}' 已存在；如需为其重置随机密码请追加 --reset-password"
            )

        existing.set_password(raw_password)
        existing.status = 1
        existing.failed_login_count = 0
        existing.locked_until = None
        existing.token_version = int(existing.token_version or 1) + 1

        if update_super_admin:
            existing.is_super_admin = 1 if super_admin else 0
            if super_admin and explicit_scope is None:
                existing.data_scope = DataScope.COMPANY.value

        if explicit_scope is not None:
            existing.data_scope = explicit_scope

        if resolved_roles:
            db.session.query(UserRole).filter(UserRole.user_id == existing.id).delete(
                synchronize_session=False
            )
            for role in resolved_roles:
                db.session.add(UserRole(user_id=existing.id, role_id=role.id))
            if explicit_scope is None and not existing.is_super_admin:
                existing.data_scope = merge_data_scopes([r.data_scope for r in resolved_roles])

        db.session.flush()

        current_role_codes = list(
            db.session.scalars(
                select(Role.role_code)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(
                    UserRole.user_id == existing.id,
                    Role.deleted_at == DELETED_AT_ZERO,
                )
                .order_by(Role.id.asc())
            ).all()
        )
        emp_name = ""
        if existing.employee_id is not None:
            emp = db.session.scalars(
                select(Employee).where(
                    Employee.id == existing.employee_id,
                    Employee.deleted_at == DELETED_AT_ZERO,
                )
            ).first()
            if emp is not None:
                emp_name = emp.name

        AuthService.record_audit(
            operator_id=op_emp_id,
            module="auth",
            action="cli_reset_password",
            biz_id=existing.id,
            detail={
                **op_meta,
                "username": existing.username,
                "is_super_admin": bool(existing.is_super_admin),
                "data_scope": existing.data_scope,
                "roles": current_role_codes,
            },
            commit=False,
        )
        return AccountCredentialResult(
            user_id=existing.id,
            username=existing.username,
            password=raw_password,
            employee_id=existing.employee_id,
            employee_name=emp_name,
            is_super_admin=bool(existing.is_super_admin),
            roles=current_role_codes,
            data_scope=existing.data_scope,
            action="RESET",
        )

    # Resolve or create linked Employee
    resolved_emp_id: int | None = None
    resolved_emp_name = ""
    if employee_id is not None:
        emp = db.session.scalars(
            select(Employee).where(
                Employee.id == employee_id,
                Employee.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if emp is None:
            raise ValueError(f"关联员工 ID={employee_id} 不存在或已删除")
        if int(emp.status or 0) != 1:
            raise ValueError(f"关联员工 ID={employee_id}（{emp.name}）已离职，无法绑定登录账号")
        resolved_emp_id = emp.id
        resolved_emp_name = emp.name
    elif not no_employee:
        resolved_emp_name = (employee_name or "").strip() or clean_username
        emp = Employee(
            name=resolved_emp_name,
            phone=(phone or "").strip(),
            status=1,
        )
        db.session.add(emp)
        db.session.flush()
        resolved_emp_id = emp.id

    if explicit_scope is not None:
        final_scope = explicit_scope
    elif super_admin:
        final_scope = DataScope.COMPANY.value
    elif resolved_roles:
        final_scope = merge_data_scopes([r.data_scope for r in resolved_roles])
    else:
        final_scope = DataScope.SELF.value

    user = UserAccount(
        username=clean_username,
        employee_id=resolved_emp_id,
        is_super_admin=1 if super_admin else 0,
        data_scope=final_scope,
        status=1,
        token_version=1,
    )
    user.set_password(raw_password)
    db.session.add(user)
    db.session.flush()

    for role in resolved_roles:
        db.session.add(UserRole(user_id=user.id, role_id=role.id))

    assigned_codes = [r.role_code for r in resolved_roles]
    AuthService.record_audit(
        operator_id=op_emp_id,
        module="auth",
        action="cli_create_user",
        biz_id=user.id,
        detail={
            **op_meta,
            "username": user.username,
            "employee_id": resolved_emp_id,
            "is_super_admin": bool(user.is_super_admin),
            "data_scope": final_scope,
            "roles": assigned_codes,
        },
        commit=False,
    )
    return AccountCredentialResult(
        user_id=user.id,
        username=user.username,
        password=raw_password,
        employee_id=resolved_emp_id,
        employee_name=resolved_emp_name,
        is_super_admin=bool(user.is_super_admin),
        roles=assigned_codes,
        data_scope=final_scope,
        action="CREATED",
    )


def create_account(
    *,
    operator: UserAccount | None = None,
    bootstrap: bool = False,
    username: str,
    employee_name: str | None = None,
    phone: str = "",
    employee_id: int | None = None,
    no_employee: bool = False,
    super_admin: bool = False,
    role_codes: Sequence[str] = (),
    data_scope: str | None = None,
    password_length: int = 16,
    include_symbols: bool = True,
    seed_roles: bool = True,
    reset_password: bool = False,
    update_super_admin: bool = False,
) -> AccountCredentialResult:
    """Create or reset a single account (requires super-admin operator or valid bootstrap)."""
    from app.extensions import db

    try:
        result = _create_or_reset_account_in_tx(
            operator=operator,
            bootstrap=bootstrap,
            username=username,
            employee_name=employee_name,
            phone=phone,
            employee_id=employee_id,
            no_employee=no_employee,
            super_admin=super_admin,
            role_codes=role_codes,
            data_scope=data_scope,
            password_length=password_length,
            include_symbols=include_symbols,
            seed_roles=seed_roles,
            reset_password=reset_password,
            update_super_admin=update_super_admin,
        )
        db.session.commit()
        return result
    except Exception:
        db.session.rollback()
        raise


def create_accounts_from_csv(
    csv_path: str | Path,
    *,
    operator: UserAccount | None,
    password_length: int = 16,
    include_symbols: bool = True,
    seed_roles: bool = True,
    reset_password: bool = False,
    no_employee: bool = False,
) -> list[AccountCredentialResult]:
    """Atomically create (or reset) multiple accounts from a UTF-8 CSV file (admin-only).

    Expected CSV columns (case-insensitive; only ``username`` is required):
        ``username,name,phone,roles,data_scope,super_admin,employee_id``
    """
    from app.extensions import db

    verified_op = _verify_operator(operator, bootstrap=False)

    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"找不到 CSV 文件: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError("CSV 文件为空或缺少表头")
        headers = {h.strip().lower() for h in reader.fieldnames if h}
        if "username" not in headers:
            raise ValueError("CSV 表头必须包含 'username' 列")

        rows = list(reader)

    if not rows:
        raise ValueError("CSV 文件中没有可处理的账号记录")

    results: list[AccountCredentialResult] = []
    seen_usernames: set[str] = set()
    try:
        for idx, raw_row in enumerate(rows, start=2):
            row = {
                (k.strip().lower() if k else ""): (v.strip() if isinstance(v, str) else "")
                for k, v in raw_row.items()
            }
            if not any(row.values()):
                continue

            username = _normalize_username(row.get("username", ""))
            if username in seen_usernames:
                raise ValueError(f"CSV 第 {idx} 行用户名 '{username}' 重复")
            seen_usernames.add(username)

            emp_id_raw = row.get("employee_id", "")
            emp_id = int(emp_id_raw) if emp_id_raw else None
            if emp_id is not None and emp_id <= 0:
                raise ValueError(f"CSV 第 {idx} 行 employee_id 必须为正整数")

            super_raw = row.get("super_admin") or row.get("is_super_admin") or ""
            is_super = _parse_bool(super_raw, field_name="super_admin") if super_raw else False
            has_super_col = bool(super_raw)

            roles_raw = row.get("roles") or row.get("role") or ""
            name_raw = row.get("name") or row.get("employee_name") or None
            scope_raw = row.get("data_scope") or None

            try:
                res = _create_or_reset_account_in_tx(
                    operator=verified_op,
                    bootstrap=False,
                    username=username,
                    employee_name=name_raw,
                    phone=row.get("phone", ""),
                    employee_id=emp_id,
                    no_employee=no_employee and emp_id is None,
                    super_admin=is_super,
                    role_codes=_parse_role_codes(roles_raw),
                    data_scope=scope_raw,
                    password_length=password_length,
                    include_symbols=include_symbols,
                    seed_roles=seed_roles,
                    reset_password=reset_password,
                    update_super_admin=has_super_col,
                )
            except ValueError as exc:
                raise ValueError(f"CSV 第 {idx} 行（{username}）失败: {exc}") from exc

            results.append(res)

        if not results:
            raise ValueError("CSV 文件中没有有效的非空记录")
        db.session.commit()
        return results
    except Exception:
        db.session.rollback()
        raise


def write_credentials_csv(path: str | Path, results: Sequence[AccountCredentialResult]) -> Path:
    """Write generated credentials to a CSV file with strict 0600 permissions."""
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as fh:
        os.fchmod(fh.fileno(), 0o600)
        writer = csv.writer(fh)
        writer.writerow(
            [
                "action",
                "user_id",
                "username",
                "employee_name",
                "employee_id",
                "is_super_admin",
                "roles",
                "data_scope",
                "password",
            ]
        )
        for item in results:
            writer.writerow(
                [
                    item.action,
                    item.user_id,
                    item.username,
                    item.employee_name,
                    item.employee_id if item.employee_id is not None else "",
                    1 if item.is_super_admin else 0,
                    ",".join(item.roles),
                    item.data_scope,
                    item.password,
                ]
            )
    return out_path


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _pad_right(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def _format_results_table(results: Sequence[AccountCredentialResult]) -> str:
    headers = ("状态", "用户名", "姓名", "超管", "角色", "数据范围", "初始随机密码")
    rows = [
        (
            r.action,
            r.username,
            r.employee_name or "-",
            "是" if r.is_super_admin else "否",
            ",".join(r.roles) if r.roles else "-",
            r.data_scope,
            r.password,
        )
        for r in results
    ]
    widths = [
        max(_display_width(h), *(_display_width(row[i]) for row in rows))
        for i, h in enumerate(headers)
    ]
    lines = [
        "  ".join(_pad_right(h, widths[i]) for i, h in enumerate(headers)),
        "  ".join("-" * w for w in widths),
    ]
    for row in rows:
        lines.append("  ".join(_pad_right(row[i], widths[i]) for i, w in enumerate(widths)))
    lines.append("")
    lines.append("提示：以上随机密码仅本次明文展示，请妥善分发并提醒用户首次登录后立即修改密码。")
    return "\n".join(lines)


def _format_roles_table(roles: Sequence[dict[str, str]]) -> str:
    if not roles:
        return "暂无可用角色。"
    lines = ["可用角色列表："]
    for r in roles:
        lines.append(
            f"  - {r['role_code']:<16} {r['role_name']} [{r['data_scope']}]  {r['remark']}"
        )
    return "\n".join(lines)


def _emit_results(
    results: Sequence[AccountCredentialResult],
    *,
    as_json: bool = False,
    output_csv: str | None = None,
) -> None:
    if output_csv:
        saved = write_credentials_csv(output_csv, results)
        if not as_json:
            click.echo(f"已导出账号凭证至 {saved}（权限 0600，分发后请及时删除该文件）")
    if as_json:
        payload: Any = results[0].to_dict() if len(results) == 1 else [r.to_dict() for r in results]
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        click.echo(_format_results_table(results))


def _resolve_cli_operator(
    *,
    admin_username: str | None,
    admin_password_stdin: bool,
    bootstrap: bool,
    use_click_prompt: bool,
) -> UserAccount | None:
    """Resolve and authenticate the super-admin operator (or validate bootstrap mode)."""
    if bootstrap:
        if has_active_super_admin():
            raise PermissionError(
                "系统已存在超级管理员，禁止使用 --bootstrap；请使用超级管理员账号认证（--admin-username）"
            )
        return None

    if not has_active_super_admin():
        raise PermissionError(
            "系统尚未初始化超级管理员，请先使用 --bootstrap --username <管理员名> 初始化首个超级管理员"
        )

    username = (admin_username or os.getenv("ERP_ADMIN_USERNAME") or "").strip()
    if not username:
        if use_click_prompt:
            username = click.prompt("超级管理员用户名", err=True).strip()
        elif sys.stdin.isatty():
            sys.stderr.write("超级管理员用户名: ")
            sys.stderr.flush()
            username = input().strip()
        else:
            raise PermissionError(
                "需要超级管理员身份认证：请传入 --admin-username（或设置 ERP_ADMIN_USERNAME）"
            )

    if admin_password_stdin:
        stream = click.get_text_stream("stdin") if use_click_prompt else sys.stdin
        password = stream.readline().rstrip("\r\n")
    elif os.getenv("ERP_ADMIN_PASSWORD"):
        password = os.getenv("ERP_ADMIN_PASSWORD", "")
    elif use_click_prompt:
        password = click.prompt("超级管理员密码", hide_input=True, err=True)
    elif sys.stdin.isatty():
        password = getpass.getpass("超级管理员密码: ", stream=sys.stderr)
    else:
        raise PermissionError(
            "非交互模式下需要提供管理员密码：请使用 --admin-password-stdin 或环境变量 ERP_ADMIN_PASSWORD"
        )

    return authenticate_super_admin(admin_username=username, admin_password=password)


def _execute_cli_action(
    *,
    operator: UserAccount | None,
    bootstrap: bool,
    username: str | None,
    employee_name: str | None,
    phone: str,
    employee_id: int | None,
    no_employee: bool,
    super_admin: bool,
    roles: Sequence[str],
    data_scope: str | None,
    password_length: int,
    no_symbols: bool,
    no_seed_roles: bool,
    reset_password: bool,
    from_csv: str | None,
    output_csv: str | None,
    list_roles: bool,
    as_json: bool,
) -> None:
    if bootstrap:
        if list_roles or from_csv or reset_password:
            raise ValueError("--bootstrap 仅用于首次初始化单个超级管理员账号，不能与 --list-roles/--from-csv/--reset-password 同时使用")
        if not username:
            raise ValueError("使用 --bootstrap 时必须指定 --username")

    if list_roles:
        avail = list_available_roles(operator=operator, seed_roles=not no_seed_roles)
        if as_json:
            click.echo(json.dumps(avail, ensure_ascii=False, indent=2))
        else:
            click.echo(_format_roles_table(avail))
        return

    if from_csv and username:
        raise ValueError("--username 与 --from-csv 不能同时使用")
    if not from_csv and not username:
        raise ValueError("请提供 --username（单个创建）或 --from-csv（批量创建），或使用 --list-roles 查看角色")

    if from_csv:
        results = create_accounts_from_csv(
            from_csv,
            operator=operator,
            password_length=password_length,
            include_symbols=not no_symbols,
            seed_roles=not no_seed_roles,
            reset_password=reset_password,
            no_employee=no_employee,
        )
    else:
        assert username is not None
        results = [
            create_account(
                operator=operator,
                bootstrap=bootstrap,
                username=username,
                employee_name=employee_name,
                phone=phone,
                employee_id=employee_id,
                no_employee=no_employee,
                super_admin=super_admin or bootstrap,
                role_codes=roles,
                data_scope=data_scope,
                password_length=password_length,
                include_symbols=not no_symbols,
                seed_roles=not no_seed_roles,
                reset_password=reset_password,
                update_super_admin=super_admin,
            )
        ]

    _emit_results(results, as_json=as_json, output_csv=output_csv)


def register_create_account_cli(app: Flask) -> None:
    """Register ``flask create-account`` CLI command on the Flask application."""

    @app.cli.command("create-account")
    @click.option(
        "--admin-username",
        type=str,
        default=None,
        help="执行本操作的超级管理员用户名（也可通过 ERP_ADMIN_USERNAME 设置）",
    )
    @click.option(
        "--admin-password-stdin",
        is_flag=True,
        default=False,
        help="从标准输入读取超级管理员密码（适用于非交互自动化）",
    )
    @click.option(
        "--bootstrap",
        is_flag=True,
        default=False,
        help="仅当系统尚无任何超级管理员时，初始化首个超级管理员账号",
    )
    @click.option("-u", "--username", type=str, default=None, help="登录用户名（2-64 位）")
    @click.option("-n", "--name", "employee_name", type=str, default=None, help="员工姓名（默认与用户名相同）")
    @click.option("-p", "--phone", type=str, default="", help="员工手机号（可选）")
    @click.option("--employee-id", type=int, default=None, help="绑定已有在职员工 ID（不自动新建员工）")
    @click.option("--no-employee", is_flag=True, default=False, help="不关联员工档案（employee_id 置空）")
    @click.option("--super-admin", is_flag=True, default=False, help="设为超级管理员")
    @click.option(
        "-r",
        "--role",
        "roles",
        multiple=True,
        help="绑定角色编码，可重复传入或逗号分隔（如 --role sales --role warehouse）",
    )
    @click.option(
        "--data-scope",
        type=click.Choice(["SELF", "SHOP", "COMPANY"], case_sensitive=False),
        default=None,
        help="数据范围（默认：超管为 COMPANY，普通账号按所选角色自动推导，无角色为 SELF）",
    )
    @click.option("--password-length", type=int, default=16, show_default=True, help="随机密码长度（8-128）")
    @click.option("--no-symbols", is_flag=True, default=False, help="仅使用大小写字母和数字，不含特殊符号")
    @click.option("--no-seed-roles", is_flag=True, default=False, help="不自动初始化系统预设角色")
    @click.option(
        "--reset-password",
        is_flag=True,
        default=False,
        help="若账号已存在，重置为新的随机密码并吊销旧登录态",
    )
    @click.option("--from-csv", type=click.Path(exists=True, dir_okay=False), default=None, help="从 CSV 批量创建账号")
    @click.option("--output-csv", type=click.Path(dir_okay=False), default=None, help="将生成的账号与随机密码导出为 CSV（0600 权限）")
    @click.option("--list-roles", is_flag=True, default=False, help="查看当前系统可用角色编码并退出")
    @click.option("--json", "as_json", is_flag=True, default=False, help="以 JSON 格式输出结果")
    def create_account_command(
        admin_username: str | None,
        admin_password_stdin: bool,
        bootstrap: bool,
        username: str | None,
        employee_name: str | None,
        phone: str,
        employee_id: int | None,
        no_employee: bool,
        super_admin: bool,
        roles: tuple[str, ...],
        data_scope: str | None,
        password_length: int,
        no_symbols: bool,
        no_seed_roles: bool,
        reset_password: bool,
        from_csv: str | None,
        output_csv: str | None,
        list_roles: bool,
        as_json: bool,
    ) -> None:
        """Admin-only: create or reset ERP accounts with cryptographically random passwords."""
        try:
            operator = _resolve_cli_operator(
                admin_username=admin_username,
                admin_password_stdin=admin_password_stdin,
                bootstrap=bootstrap,
                use_click_prompt=True,
            )
            _execute_cli_action(
                operator=operator,
                bootstrap=bootstrap,
                username=username,
                employee_name=employee_name,
                phone=phone,
                employee_id=employee_id,
                no_employee=no_employee,
                super_admin=super_admin,
                roles=roles,
                data_scope=data_scope,
                password_length=password_length,
                no_symbols=no_symbols,
                no_seed_roles=no_seed_roles,
                reset_password=reset_password,
                from_csv=from_csv,
                output_csv=output_csv,
                list_roles=list_roles,
                as_json=as_json,
            )
        except Exception as exc:
            raise click.ClickException(str(exc)) from exc


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="星尘生物 ERP 账号创建/重置脚本（仅超级管理员可用，自动生成密码学安全随机强密码）",
    )
    parser.add_argument(
        "--admin-username",
        default=None,
        help="执行本操作的超级管理员用户名（也可通过 ERP_ADMIN_USERNAME 设置）",
    )
    parser.add_argument(
        "--admin-password-stdin",
        action="store_true",
        help="从标准输入读取超级管理员密码（适用于非交互自动化）",
    )
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="仅当系统尚无任何超级管理员时，初始化首个超级管理员账号",
    )
    parser.add_argument("-u", "--username", help="登录用户名（2-64 位）")
    parser.add_argument("-n", "--name", dest="employee_name", help="员工姓名（默认与用户名相同）")
    parser.add_argument("-p", "--phone", default="", help="员工手机号（可选）")
    parser.add_argument("--employee-id", type=int, default=None, help="绑定已有在职员工 ID")
    parser.add_argument("--no-employee", action="store_true", help="不关联员工档案")
    parser.add_argument("--super-admin", action="store_true", help="设为超级管理员")
    parser.add_argument(
        "-r",
        "--role",
        dest="roles",
        action="append",
        default=[],
        help="绑定角色编码，可重复传入或逗号分隔（如 --role sales）",
    )
    parser.add_argument(
        "--data-scope",
        choices=["SELF", "SHOP", "COMPANY", "self", "shop", "company"],
        default=None,
        help="数据范围（SELF / SHOP / COMPANY）",
    )
    parser.add_argument(
        "--password-length",
        type=int,
        default=16,
        help="随机密码长度（默认 16，范围 8-128）",
    )
    parser.add_argument(
        "--no-symbols",
        action="store_true",
        help="仅生成字母和数字，不包含特殊符号",
    )
    parser.add_argument(
        "--no-seed-roles",
        action="store_true",
        help="不自动初始化系统预设角色",
    )
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="若账号已存在，重置为新的随机密码并吊销旧登录态",
    )
    parser.add_argument("--from-csv", help="从 CSV 批量创建账号")
    parser.add_argument("--output-csv", help="导出账号与随机密码到 CSV（0600 权限）")
    parser.add_argument("--list-roles", action="store_true", help="列出可用角色编码并退出")
    parser.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出")
    parser.add_argument(
        "--env-file",
        default=None,
        help="显式指定 .env 文件路径（默认读取 xing_chen_bio_backend/.env）",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="显式覆盖数据库连接串 SQLALCHEMY_DATABASE_URI",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="仅用于本地全新开发库：若表不存在则执行 db.create_all()",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    env_path = Path(args.env_file) if args.env_file else BACKEND_ROOT / ".env"
    if args.env_file and not env_path.is_file():
        print(f"[ERROR] 找不到指定的环境变量文件: {env_path}", file=sys.stderr)
        return 1
    if env_path.is_file():
        load_dotenv(env_path, override=bool(args.env_file))

    from app import create_app
    from app.extensions import db

    overrides: dict[str, Any] = {}
    if args.database_url:
        overrides["SQLALCHEMY_DATABASE_URI"] = args.database_url
    app = create_app(os.getenv("FLASK_ENV", "development"), config_overrides=overrides or None)

    with app.app_context():
        if args.init_db:
            db.create_all()

        try:
            operator = _resolve_cli_operator(
                admin_username=args.admin_username,
                admin_password_stdin=args.admin_password_stdin,
                bootstrap=args.bootstrap,
                use_click_prompt=False,
            )
            _execute_cli_action(
                operator=operator,
                bootstrap=args.bootstrap,
                username=args.username,
                employee_name=args.employee_name,
                phone=args.phone,
                employee_id=args.employee_id,
                no_employee=args.no_employee,
                super_admin=args.super_admin,
                roles=args.roles,
                data_scope=args.data_scope,
                password_length=args.password_length,
                no_symbols=args.no_symbols,
                no_seed_roles=args.no_seed_roles,
                reset_password=args.reset_password,
                from_csv=args.from_csv,
                output_csv=args.output_csv,
                list_roles=args.list_roles,
                as_json=args.as_json,
            )
            return 0
        except Exception as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
