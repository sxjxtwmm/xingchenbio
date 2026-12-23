"""P3-2 供应商来源隐藏口径回归（2026-12-23 老板确认）。

口径：销售可查看采购底价/成本（purchase_price 保留），但不能知道供应商是谁：
- 供应商档案、供应商报价、采购单接口对销售员(sales) 403；
- 库存批次/效期等业务单据中的 supplier_id 与采购关联 ID 对销售掩码；
- 采购/供应商/收货/发货/财务等履职角色不受影响。
"""

from __future__ import annotations

from types import SimpleNamespace

from app.api.v1.inventory import _mask_supplier_source
from app.core.constants import DataScope
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.org import Employee


def _seed_purchase_data(client, headers):
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": "VISWH", "warehouse_name": "可见性测试仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": "SUP-VIS-1", "supplier_name": "秘密原料厂"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": "可见性原料", "cas_no": "1111-22-3"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "VIS-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "B-VIS-01",
            "qty": "5.0000",
            "purchase_price": "100.0000",
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()
    return {"wh": wh, "sup": sup, "sku": sku}


def _sales_headers(client, app):
    with app.app_context():
        emp = Employee(name="销售小王", status=1)
        db.session.add(emp)
        db.session.flush()

        role = db.session.query(Role).filter(Role.role_code == "sales").one()
        user = UserAccount(
            username="sales_vis",
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=DataScope.SELF.value,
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
        json={"username": "sales_vis", "password": "Password123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_sales_cannot_access_supplier_and_purchase_apis(client, auth_headers, app):
    _seed_purchase_data(client, auth_headers)
    sales = _sales_headers(client, app)

    assert client.get("/api/v1/partners/suppliers", headers=sales).status_code == 403
    assert (
        client.get("/api/v1/partners/supplier-quotes", headers=sales).status_code == 403
    )
    assert client.get("/api/v1/purchases", headers=sales).status_code == 403


def test_sales_sees_cost_but_not_supplier_on_batches(client, auth_headers, app):
    m = _seed_purchase_data(client, auth_headers)
    sales = _sales_headers(client, app)

    resp = client.get(
        f"/api/v1/inventory/batches?sku_id={m['sku']['id']}", headers=sales
    )
    assert resp.status_code == 200, resp.get_json()
    rows = resp.get_json()["data"]
    assert rows, "应至少有一个批次"
    batch = rows[0]

    # 供应商身份与采购关联全部隐藏
    assert batch["supplier_id"] is None
    assert batch["purchase_order_id"] is None
    assert batch["purchase_item_id"] is None
    # 采购底价/成本按老板口径保留可见
    assert str(batch["purchase_price"]) == "100.0000"

    # 效期告警出口同样掩码
    expiry = client.get(
        "/api/v1/inventory/expiry-alerts?warning_days=90", headers=sales
    )
    assert expiry.status_code == 200
    for row in expiry.get_json()["data"]:
        assert row.get("supplier_id") is None

    # 管理员（采购/老板视角）仍能看到真实供应商，证明不是造数为空导致的假通过
    admin_rows = client.get(
        f"/api/v1/inventory/batches?sku_id={m['sku']['id']}", headers=auth_headers
    ).get_json()["data"]
    assert admin_rows[0]["supplier_id"] == m["sup"]["id"]


def test_mask_helper_permission_matrix(app):
    row = {
        "supplier_id": 7,
        "purchase_order_id": 9,
        "purchase_item_id": 11,
        "purchase_price": "100.0000",
    }

    def ctx(perms, super_admin=False):
        return SimpleNamespace(
            is_super_admin=super_admin,
            has_permission=lambda p: p in perms,
        )

    with app.app_context():
        # 纯销售：遮供应商，价格字段原样保留
        sales_out = _mask_supplier_source(
            dict(row), ctx({"order:write", "customer:write"})
        )
        assert sales_out["supplier_id"] is None
        assert sales_out["purchase_order_id"] is None
        assert sales_out["purchase_item_id"] is None
        assert sales_out["purchase_price"] == "100.0000"

        # 财务 / 收货 / 代发发货等履职角色放行
        for code in ("finance:read", "purchase:receive", "fulfillment:ship"):
            out = _mask_supplier_source(dict(row), ctx({code}))
            assert out["supplier_id"] == 7, code

        # 超管放行
        assert _mask_supplier_source(dict(row), ctx(set(), True))["supplier_id"] == 7
