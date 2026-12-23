"""P2-4/L7 发货收款风控回归（2026-12-23）。

口径（老板未最终拍板强控强度，默认 audit 先观察）：
- SHIP_PAYMENT_CHECK_MODE=off：不评估；
- audit（默认）：先款后货(PREPAID)订单仍有未收余额时，发货不阻断，
  响应回传 payment_warning 且发货审计写 payment_risk；
- block：仓管等无 finance:write 权限角色发货被硬拦截（尚未写发货单/扣库存），
  超级管理员/财务可放行并标记 override；
- 已结清订单、月结/已挂账单订单不提示。
"""

from __future__ import annotations

import json
from decimal import Decimal

from app.core.constants import DataScope
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.auth import AuditLog
from app.models.org import Employee


def _seed(client, auth_headers, *, paid: bool):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "发货风控主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "发货风控店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "PAYWH", "warehouse_name": "发货风控仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-PAY-1", "supplier_name": "风控供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "先款客户", "phone": "13800003333"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "发货风控原料", "cas_no": "0000-00-2"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "PAY-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "B-PAY-01",
            "qty": "10.0000",
            "purchase_price": "100.0000",
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": paid,
            "items": [
                {"sku_id": sku["id"], "quantity": "1", "unit": "kg", "unit_price": "200.0000"}
            ],
        },
    )
    assert order.status_code in (200, 201), order.get_json()
    order_data = order.get_json()["data"]
    return {"wh": wh, "order": order_data}


def _ship_payload(m):
    item = m["order"]["items"][0]
    return {
        "order_id": m["order"]["id"],
        "warehouse_id": m["wh"]["id"],
        "logistics_company": "顺丰速运",
        "tracking_no": "SF-PAY-01",
        "shipping_cost": "0.00",
        "items": [{"order_item_id": item["id"], "quantity": "1"}],
    }


def _warehouse_headers(client, app, username: str):
    with app.app_context():
        emp = Employee(name="风控仓管", status=1)
        db.session.add(emp)
        db.session.flush()
        role = db.session.query(Role).filter(Role.role_code == "warehouse").one()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=DataScope.COMPANY.value,
            status=1,
            token_version=1,
        )
        user.set_password("Password123!")
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        db.session.commit()
    token = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_audit_mode_warns_but_allows_ship(app, client, auth_headers):
    app.config["SHIP_PAYMENT_CHECK_MODE"] = "audit"
    m = _seed(client, auth_headers, paid=False)

    resp = client.post(
        "/api/v1/fulfillment/deliveries", headers=auth_headers, json=_ship_payload(m)
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()["data"]
    warning = data.get("payment_warning")
    assert warning is not None
    assert warning["action"] == "warn"
    assert Decimal(warning["unpaid_amount"]) == Decimal("200.00")

    with app.app_context():
        log = (
            db.session.query(AuditLog)
            .filter_by(module="fulfillment", action="ship", biz_id=str(data["id"]))
            .first()
        )
        detail = json.loads(log.detail_json)
        assert detail["payment_risk"]["unpaid_amount"] == "200.00"


def test_block_mode_blocks_warehouse_until_override(app, client, auth_headers):
    app.config["SHIP_PAYMENT_CHECK_MODE"] = "block"
    m = _seed(client, auth_headers, paid=False)
    wh_headers = _warehouse_headers(client, app, "wh_pay_block_20261223")

    blocked = client.post(
        "/api/v1/fulfillment/deliveries", headers=wh_headers, json=_ship_payload(m)
    )
    assert blocked.status_code in (400, 403), blocked.get_json()
    assert "未收" in json.dumps(blocked.get_json(), ensure_ascii=False)

    # 被拦截后订单仍未发货
    detail = client.get(
        f"/api/v1/orders/{m['order']['id']}", headers=auth_headers
    ).get_json()["data"]
    assert detail["order_status"] not in ("DELIVERED", "PARTIAL_DELIVERED")

    # 超级管理员（等价 finance 放行权）可 override 发货
    ok = client.post(
        "/api/v1/fulfillment/deliveries", headers=auth_headers, json=_ship_payload(m)
    )
    assert ok.status_code == 201, ok.get_json()
    warning = ok.get_json()["data"].get("payment_warning")
    assert warning is not None and warning["action"] == "override"


def test_paid_order_has_no_payment_warning(app, client, auth_headers):
    app.config["SHIP_PAYMENT_CHECK_MODE"] = "block"
    m = _seed(client, auth_headers, paid=True)

    resp = client.post(
        "/api/v1/fulfillment/deliveries", headers=auth_headers, json=_ship_payload(m)
    )
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()["data"].get("payment_warning") is None
