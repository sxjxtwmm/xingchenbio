"""发货权限收口回归（2026-12-23 老板确认）。

口径：订单发货/签收（含供应商代发）只有仓管(warehouse)和管理员能操作；
店长(shop_manager)、销售经理(sales_manager)、销售员(sales)均无
fulfillment:ship。店长/经理原本借发货权可读供应商目录，收权后同样 403，
与“销售线可见成本、不可见供应商身份”的口径一致。
"""

from __future__ import annotations

import pytest

from app.core.constants import DataScope
from app.core.permissions import PRESET_ROLE_TEMPLATES
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.org import Employee


def _role_headers(client, app, role_code: str, username: str):
    scope = {
        "sales": DataScope.SELF.value,
        "shop_manager": DataScope.SHOP.value,
        "sales_manager": DataScope.COMPANY.value,
        "warehouse": DataScope.COMPANY.value,
    }[role_code]

    with app.app_context():
        emp = Employee(name=f"{role_code}发货权限测试", status=1)
        db.session.add(emp)
        db.session.flush()

        role = db.session.query(Role).filter(Role.role_code == role_code).one()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=scope,
            status=1,
            token_version=1,
        )
        user.set_password("Password123!")
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        db.session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Password123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_preset_templates_ship_only_warehouse():
    perms_by_role = {
        str(tpl["role_code"]): set(tpl.get("perms", []))
        for tpl in PRESET_ROLE_TEMPLATES
    }

    assert "fulfillment:ship" in perms_by_role["warehouse"]
    for code in ("sales", "shop_manager", "sales_manager"):
        assert "fulfillment:ship" not in perms_by_role[code], code

    # 退货/寄样权限不在本次收口范围，店长与销售仍保留
    assert "fulfillment:return" in perms_by_role["shop_manager"]
    assert "fulfillment:sample" in perms_by_role["sales"]


@pytest.mark.parametrize("role_code,username", [
    ("shop_manager", "mgr_ship_20261223"),
    ("sales_manager", "smgr_ship_20261223"),
])
def test_sales_managers_blocked_from_ship_and_supplier_dir(
    client, app, role_code, username
):
    headers = _role_headers(client, app, role_code, username)

    # 发货、批量发货、签收均被权限层拦截（空 body 也应先判权限，返回 403）
    assert (
        client.post("/api/v1/fulfillment/deliveries", headers=headers, json={}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/fulfillment/deliveries/batch", headers=headers, json={}
        ).status_code
        == 403
    )
    assert (
        client.patch(
            "/api/v1/fulfillment/deliveries/1/sign", headers=headers
        ).status_code
        == 403
    )

    # 店长/经理不再因发货职责而拥有供应商目录只读权限
    assert (
        client.get("/api/v1/partners/suppliers", headers=headers).status_code == 403
    )


def test_warehouse_passes_ship_permission_layer(client, app):
    headers = _role_headers(client, app, "warehouse", "wh_ship_20261223")

    # 仓管有发货权：空 body 应越过权限层，停在参数校验（400/422），而不是 403
    resp = client.post("/api/v1/fulfillment/deliveries", headers=headers, json={})
    assert resp.status_code in (400, 422), resp.get_json()
