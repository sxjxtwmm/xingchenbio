"""Integration tests for admin-only `scripts/create_account.py` and `flask create-account`."""

from __future__ import annotations

import csv
import json
import stat
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO, DataScope
from app.extensions import db
from app.models.auth import AuditLog, UserAccount
from app.models.org import Employee
from app.schemas.auth import _validate_strong_password
from scripts.create_account import (
    _DIGITS,
    _LOWER,
    _SYMBOLS,
    _UPPER,
    authenticate_super_admin,
    create_account,
    create_accounts_from_csv,
    generate_random_password,
    list_available_roles,
    main as script_main,
    write_credentials_csv,
)


def _auth_seeded_admin() -> UserAccount:
    return authenticate_super_admin(admin_username="admin", admin_password="Password123!")


def test_generate_random_password_strength_and_uniqueness():
    samples = [generate_random_password() for _ in range(50)]
    assert len(set(samples)) == 50
    for pwd in samples:
        assert len(pwd) == 16
        assert _validate_strong_password(pwd) == pwd
        assert any(c in _UPPER for c in pwd)
        assert any(c in _LOWER for c in pwd)
        assert any(c in _DIGITS for c in pwd)
        assert any(c in _SYMBOLS for c in pwd)
        for ambiguous in "0Oo1lI":
            assert ambiguous not in pwd

    alnum = generate_random_password(length=12, include_symbols=False)
    assert len(alnum) == 12
    assert _validate_strong_password(alnum) == alnum
    assert not any(c in _SYMBOLS for c in alnum)

    with pytest.raises(ValueError, match="8 到 128"):
        generate_random_password(length=7)
    with pytest.raises(ValueError, match="8 到 128"):
        generate_random_password(length=129)


def test_admin_only_guard_blocks_non_admin_and_unauthenticated_calls(app):
    with app.app_context():
        admin = _auth_seeded_admin()

        # Unauthenticated direct call is refused
        with pytest.raises(PermissionError, match="仅超级管理员"):
            create_account(username="unauth_user")
        with pytest.raises(PermissionError, match="仅超级管理员"):
            list_available_roles(operator=None)

        # Bootstrap is strictly blocked once any active super admin exists
        with pytest.raises(PermissionError, match="禁止使用 --bootstrap"):
            create_account(bootstrap=True, username="rogue_admin")

        # Create a regular (non-super-admin) sales account
        sales_res = create_account(
            operator=admin,
            username="normal_sales",
            employee_name="普通销售",
            role_codes=["sales"],
        )

        # Non-super-admin cannot authenticate for CLI use (even with valid password)
        with pytest.raises(PermissionError, match="仅超级管理员"):
            authenticate_super_admin(
                admin_username="normal_sales",
                admin_password=sales_res.password,
            )

        denied_logs = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "auth",
                AuditLog.action == "cli_admin_auth_denied",
                AuditLog.biz_id == str(sales_res.user_id),
            )
        ).all()
        assert len(denied_logs) == 1

        # Passing a non-super-admin ORM object directly is also rejected
        sales_user = db.session.get(UserAccount, sales_res.user_id)
        assert sales_user is not None
        with pytest.raises(PermissionError, match="仅活跃的超级管理员"):
            create_account(operator=sales_user, username="escalated_user")

        # Passing a forged unsaved super-admin object is rejected by DB re-check
        forged = UserAccount(id=999999, username="fake", is_super_admin=1, status=1)
        with pytest.raises(PermissionError, match="仅活跃的超级管理员"):
            create_account(operator=forged, username="forged_target")


def test_admin_auth_rejects_wrong_password_locks_and_blocks_resigned_admin(app):
    with app.app_context():
        admin = _auth_seeded_admin()
        second_admin = create_account(
            operator=admin,
            username="admin_two",
            employee_name="副管理员",
            super_admin=True,
        )

        # 5 wrong passwords lock the admin account
        for attempt in range(5):
            expected_msg = "已锁定" if attempt == 4 else "用户名或密码错误"
            with pytest.raises(PermissionError, match=expected_msg):
                authenticate_super_admin(
                    admin_username="admin_two",
                    admin_password="WrongPassword999!",
                )

        # Even the right password is rejected while locked
        with pytest.raises(PermissionError, match="已临时锁定"):
            authenticate_super_admin(
                admin_username="admin_two",
                admin_password=second_admin.password,
            )

        # Unlock, then mark linked employee resigned -> still blocked
        user_two = db.session.get(UserAccount, second_admin.user_id)
        assert user_two is not None and user_two.employee_id is not None
        user_two.locked_until = None
        user_two.failed_login_count = 0
        emp_two = db.session.get(Employee, user_two.employee_id)
        assert emp_two is not None
        emp_two.status = 0
        db.session.commit()

        with pytest.raises(PermissionError, match="已离职"):
            authenticate_super_admin(
                admin_username="admin_two",
                admin_password=second_admin.password,
            )


def test_create_super_admin_and_login_without_leaking_password_in_audit(app, client):
    with app.app_context():
        admin = _auth_seeded_admin()
        res = create_account(
            operator=admin,
            username="boss_ops",
            employee_name="运营总监",
            phone="13800138888",
            super_admin=True,
        )
        assert res.action == "CREATED"
        assert res.is_super_admin is True
        assert res.data_scope == DataScope.COMPANY.value
        assert res.employee_id is not None
        assert res.employee_name == "运营总监"
        assert len(res.password) == 16

        # AuditLog records verified operator and NEVER contains plaintext password
        logs = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "auth",
                AuditLog.action == "cli_create_user",
                AuditLog.biz_id == str(res.user_id),
            )
        ).all()
        assert len(logs) == 1
        assert logs[0].operator_id == admin.employee_id
        detail = json.loads(logs[0].detail_json or "{}")
        assert detail["operator_username"] == "admin"
        assert detail["operator_user_id"] == admin.id
        assert res.password not in (logs[0].detail_json or "")

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "boss_ops", "password": res.password},
    )
    assert resp.status_code == 200
    body = resp.get_json()["data"]
    assert body["user"]["username"] == "boss_ops"
    assert body["user"]["is_super_admin"] is True
    assert body["user"]["data_scope"] == "COMPANY"


def test_create_role_based_account_and_scope_derivation(app, client):
    with app.app_context():
        admin = _auth_seeded_admin()
        sales_res = create_account(
            operator=admin,
            username="sales_li",
            employee_name="李销售",
            role_codes=["sales"],
        )
        assert sales_res.is_super_admin is False
        assert sales_res.roles == ["sales"]
        assert sales_res.data_scope == DataScope.SELF.value

        combo_res = create_account(
            operator=admin,
            username="lead_wang",
            employee_name="王店长",
            role_codes=["sales", "shop_manager"],
        )
        assert combo_res.roles == ["sales", "shop_manager"]
        assert combo_res.data_scope == DataScope.SHOP.value

        with pytest.raises(ValueError, match="角色不存在: ghost_role"):
            create_account(operator=admin, username="bad_role_user", role_codes=["ghost_role"])

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": "sales_li", "password": sales_res.password},
    )
    assert resp.status_code == 200
    user = resp.get_json()["data"]["user"]
    assert user["roles"] == ["sales"]
    assert "order:write" in user["permissions"]
    assert "fulfillment:ship" not in user["permissions"]


def test_employee_binding_validation_and_no_employee(app):
    with app.app_context():
        admin = _auth_seeded_admin()
        active_emp = Employee(name="在职员工", phone="13900001111", status=1)
        resigned_emp = Employee(name="离职员工", phone="13900002222", status=0)
        db.session.add_all([active_emp, resigned_emp])
        db.session.commit()

        bound = create_account(
            operator=admin,
            username="bound_user",
            employee_id=active_emp.id,
            role_codes=["warehouse"],
        )
        assert bound.employee_id == active_emp.id
        assert bound.employee_name == "在职员工"
        assert bound.data_scope == DataScope.COMPANY.value

        no_emp = create_account(operator=admin, username="service_bot", no_employee=True)
        assert no_emp.employee_id is None
        assert no_emp.employee_name == ""

        with pytest.raises(ValueError, match="已离职"):
            create_account(operator=admin, username="resigned_user", employee_id=resigned_emp.id)

        with pytest.raises(ValueError, match="不存在"):
            create_account(operator=admin, username="missing_emp_user", employee_id=999999)


def test_duplicate_rejected_and_reset_password_revokes_old_token_and_unlocks(app, client):
    with app.app_context():
        admin = _auth_seeded_admin()
        created = create_account(
            operator=admin,
            username="fin_zhao",
            employee_name="赵财务",
            role_codes=["finance"],
        )
        with pytest.raises(ValueError, match="已存在"):
            create_account(operator=admin, username="fin_zhao")

    login1 = client.post(
        "/api/v1/auth/login",
        json={"username": "fin_zhao", "password": created.password},
    )
    assert login1.status_code == 200
    old_token = login1.get_json()["data"]["access_token"]

    with app.app_context():
        admin = _auth_seeded_admin()
        user = db.session.scalars(
            select(UserAccount).where(
                UserAccount.username == "fin_zhao",
                UserAccount.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        assert user is not None
        user.failed_login_count = 5
        user.locked_until = datetime.now() + timedelta(minutes=15)
        db.session.commit()

        reset = create_account(operator=admin, username="fin_zhao", reset_password=True)
        assert reset.action == "RESET"
        assert reset.password != created.password
        assert reset.roles == ["finance"]

    me_old = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"})
    assert me_old.status_code == 401

    fail_old_pwd = client.post(
        "/api/v1/auth/login",
        json={"username": "fin_zhao", "password": created.password},
    )
    assert fail_old_pwd.status_code == 401

    login2 = client.post(
        "/api/v1/auth/login",
        json={"username": "fin_zhao", "password": reset.password},
    )
    assert login2.status_code == 200


def test_batch_csv_creation_atomic_rollback_and_0600_export(app, client, tmp_path):
    good_csv = tmp_path / "accounts.csv"
    good_csv.write_text(
        "username,name,phone,roles,data_scope,super_admin\n"
        "csv_buyer,采购甲,13800001001,purchaser,,0\n"
        "csv_wh,仓管乙,13800001002,warehouse;purchaser,COMPANY,0\n"
        "csv_admin,超管丙,13800001003,,,1\n",
        encoding="utf-8-sig",
    )

    with app.app_context():
        admin = _auth_seeded_admin()
        results = create_accounts_from_csv(good_csv, operator=admin)
        assert len(results) == 3
        assert len({r.password for r in results}) == 3
        assert results[0].roles == ["purchaser"]
        assert results[1].roles == ["warehouse", "purchaser"]
        assert results[2].is_super_admin is True
        assert results[2].data_scope == DataScope.COMPANY.value

    out_csv = tmp_path / "credentials.csv"
    write_credentials_csv(out_csv, results)
    mode = stat.S_IMODE(out_csv.stat().st_mode)
    assert mode == 0o600
    with out_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        exported = list(csv.DictReader(fh))
    assert [r["username"] for r in exported] == ["csv_buyer", "csv_wh", "csv_admin"]
    assert [r["password"] for r in exported] == [r.password for r in results]

    for item in results:
        resp = client.post(
            "/api/v1/auth/login",
            json={"username": item.username, "password": item.password},
        )
        assert resp.status_code == 200

    bad_csv = tmp_path / "bad_accounts.csv"
    bad_csv.write_text(
        "username,name,roles\n"
        "rollback_ok_user,应回滚用户,sales\n"
        "rollback_bad_user,错误角色用户,nonexistent_role\n",
        encoding="utf-8",
    )
    with app.app_context():
        admin = _auth_seeded_admin()
        with pytest.raises(ValueError, match="第 3 行"):
            create_accounts_from_csv(bad_csv, operator=admin)
        leaked = db.session.scalars(
            select(UserAccount).where(UserAccount.username == "rollback_ok_user")
        ).first()
        assert leaked is None


def test_flask_cli_enforces_admin_auth_and_standalone_bootstrap(app, tmp_path, monkeypatch):
    runner = app.test_cli_runner()

    # Non-admin CLI attempt fails cleanly
    with app.app_context():
        admin = _auth_seeded_admin()
        sales_res = create_account(operator=admin, username="cli_normal", role_codes=["sales"])

    denied = runner.invoke(
        args=[
            "create-account",
            "--admin-username",
            "cli_normal",
            "--admin-password-stdin",
            "--username",
            "should_not_create",
        ],
        input=f"{sales_res.password}\n",
    )
    assert denied.exit_code != 0
    assert "仅超级管理员" in denied.output

    # Bootstrap rejected when admin already exists
    bootstrap_blocked = runner.invoke(
        args=["create-account", "--bootstrap", "--username", "second_root"]
    )
    assert bootstrap_blocked.exit_code != 0
    assert "禁止使用 --bootstrap" in bootstrap_blocked.output

    # Valid super-admin via --admin-password-stdin can list roles and create accounts
    roles_res = runner.invoke(
        args=[
            "create-account",
            "--admin-username",
            "admin",
            "--admin-password-stdin",
            "--list-roles",
            "--json",
        ],
        input="Password123!\n",
    )
    assert roles_res.exit_code == 0, roles_res.output
    roles_data = json.loads(roles_res.output)
    assert "sales" in {r["role_code"] for r in roles_data}

    out_csv = tmp_path / "cli_out.csv"
    create_res = runner.invoke(
        args=[
            "create-account",
            "--admin-username",
            "admin",
            "--admin-password-stdin",
            "--username",
            "cli_sales",
            "--name",
            "命令行销售",
            "--role",
            "sales",
            "--password-length",
            "18",
            "--output-csv",
            str(out_csv),
            "--json",
        ],
        input="Password123!\n",
    )
    assert create_res.exit_code == 0, create_res.output
    payload = json.loads(create_res.output)
    assert payload["username"] == "cli_sales"
    assert payload["action"] == "CREATED"
    assert len(payload["password"]) == 18
    assert out_csv.is_file()
    assert stat.S_IMODE(out_csv.stat().st_mode) == 0o600

    # Standalone script on an empty SQLite DB:
    # 1) Normal mode without bootstrap fails until first super admin is initialized
    sqlite_db = tmp_path / "standalone.db"
    db_url = f"sqlite:///{sqlite_db}"
    rc_no_bootstrap = script_main(
        [
            "--database-url",
            db_url,
            "--init-db",
            "--username",
            "early_user",
        ]
    )
    assert rc_no_bootstrap == 1

    # 2) --bootstrap succeeds once to initialize the first super admin
    boot_csv = tmp_path / "boot.csv"
    rc_boot = script_main(
        [
            "--database-url",
            db_url,
            "--init-db",
            "--bootstrap",
            "--username",
            "root_admin",
            "--name",
            "初始超管",
            "--no-symbols",
            "--password-length",
            "14",
            "--output-csv",
            str(boot_csv),
        ]
    )
    assert rc_boot == 0
    with boot_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        boot_row = next(csv.DictReader(fh))
    boot_password = boot_row["password"]
    assert len(boot_password) == 14

    # 3) A second --bootstrap is now refused
    rc_boot_again = script_main(
        [
            "--database-url",
            db_url,
            "--bootstrap",
            "--username",
            "second_boot",
        ]
    )
    assert rc_boot_again == 1

    # 4) Subsequent creation works when authenticated with the bootstrapped super admin
    monkeypatch.setenv("ERP_ADMIN_USERNAME", "root_admin")
    monkeypatch.setenv("ERP_ADMIN_PASSWORD", boot_password)
    rc_create_by_admin = script_main(
        [
            "--database-url",
            db_url,
            "--username",
            "staff_one",
            "--name",
            "一线员工",
            "--role",
            "sales",
        ]
    )
    assert rc_create_by_admin == 0


def test_audit_log_attributes_no_employee_super_admin_operator(app, client, auth_headers):
    with app.app_context():
        admin = _auth_seeded_admin()
        no_emp_admin = create_account(
            operator=admin,
            username="ops_no_emp",
            no_employee=True,
            super_admin=True,
        )
        assert no_emp_admin.employee_id is None

        verified_no_emp = authenticate_super_admin(
            admin_username="ops_no_emp",
            admin_password=no_emp_admin.password,
        )
        target = create_account(
            operator=verified_no_emp,
            username="target_sales",
            employee_name="目标销售",
            role_codes=["sales"],
        )

    resp = client.get(
        "/api/v1/auth/audit-logs?module=auth&action=cli_create_user",
        headers=auth_headers,
    )
    assert resp.status_code == 200
    items = resp.get_json()["data"]["items"]
    matching = [row for row in items if row["biz_id"] == str(target.user_id)]
    assert len(matching) == 1
    row = matching[0]
    assert row["operator_id"] is None
    assert row["operator_username"] == "ops_no_emp"
    assert row["operator_name"] == "管理员(ops_no_emp)"
    assert row["operator_username"] != "target_sales"
    assert row["operator_name"] != "管理员(target_sales)"


def test_audit_log_attributes_bootstrap_operator(app, client, auth_headers):
    with app.app_context():
        db.session.add(
            AuditLog(
                operator_id=None,
                module="auth",
                action="cli_create_user",
                biz_id="90001",
                detail_json=json.dumps(
                    {
                        "operator_user_id": None,
                        "operator_username": "bootstrap",
                        "bootstrap": True,
                        "username": "init_root",
                    },
                    ensure_ascii=False,
                ),
            )
        )
        db.session.commit()

    resp = client.get(
        "/api/v1/auth/audit-logs?module=auth&action=cli_create_user",
        headers=auth_headers,
    )
    assert resp.status_code == 200
    items = resp.get_json()["data"]["items"]
    matching = [row for row in items if row["biz_id"] == "90001"]
    assert len(matching) == 1
    row = matching[0]
    assert row["operator_id"] is None
    assert row["operator_username"] == "bootstrap"
    assert row["operator_name"] == "系统初始化引导"
    assert row["operator_username"] != "init_root"

