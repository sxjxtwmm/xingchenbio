from __future__ import annotations

import json

from app.core.constants import DataScope
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.org import Employee


def _seed_order_env(client, headers):
    ent_resp = client.post(
        "/api/v1/org/entities",
        headers=headers,
        json={
            "entity_name": "快递测试主体有限公司",
            "taxpayer_type": "GENERAL",
            "tax_no": "91610100MATRK001",
            "legal_person": "张总",
            "contact_person": "李财务",
            "contact_phone": "13800001111",
        },
    )
    assert ent_resp.status_code in (200, 201), ent_resp.get_json()
    ent = ent_resp.get_json()["data"]

    shop_resp = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": "快递展示测试店", "platform": "OFFLINE"},
    )
    assert shop_resp.status_code in (200, 201), shop_resp.get_json()
    shop = shop_resp.get_json()["data"]

    wh_resp = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": "TRKWH", "warehouse_name": "快递测试仓"},
    )
    assert wh_resp.status_code in (200, 201), wh_resp.get_json()
    wh = wh_resp.get_json()["data"]

    sup_resp = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": "SUP-TRK-01", "supplier_name": "绝密代发工厂"},
    )
    assert sup_resp.status_code in (200, 201), sup_resp.get_json()
    sup = sup_resp.get_json()["data"]

    cust_resp = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={
            "customer_name": "快递测试客户",
            "customer_type": 1,
            "license_name": "快递测试客户有限公司",
            "credit_code": "91610100MACUST01",
            "contact_person": "王采购",
            "phone": "13900002222",
        },
    )
    assert cust_resp.status_code in (200, 201), cust_resp.get_json()
    cust = cust_resp.get_json()["data"]

    spu_resp = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": "快递测试原料", "cas_no": "2222-33-4"},
    )
    assert spu_resp.status_code in (200, 201), spu_resp.get_json()
    spu = spu_resp.get_json()["data"]

    sku_resp = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "TRK-KG-01",
            "base_unit": "kg",
        },
    )
    assert sku_resp.status_code in (200, 201), sku_resp.get_json()
    sku = sku_resp.get_json()["data"]

    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "B-TRK-01",
            "qty": "50.0000",
            "purchase_price": "100.0000",
            "expire_date": "2028-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()
    return {
        "shop": shop,
        "wh": wh,
        "sup": sup,
        "cust": cust,
        "sku": sku,
    }


def _create_order(
    client,
    headers,
    env,
    *,
    qty: str = "2.0000",
    employee_id: int | None = None,
    remark: str = "",
):
    payload = {
        "shop_id": env["shop"]["id"],
        "customer_id": env["cust"]["id"],
        "consignee": "测试收货人",
        "paid": True,
        "remark": remark,
        "items": [
            {
                "sku_id": env["sku"]["id"],
                "quantity": qty,
                "unit": "kg",
                "unit_price": "180.0000",
            }
        ],
    }
    if employee_id is not None:
        payload["employee_id"] = employee_id
    resp = client.post("/api/v1/orders", headers=headers, json=payload)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _ship_self(
    client,
    headers,
    *,
    order: dict,
    warehouse_id: int,
    qty: str,
    logistics_company: str,
    tracking_no: str,
):
    resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=headers,
        json={
            "order_id": order["id"],
            "warehouse_id": warehouse_id,
            "delivery_type": "SELF",
            "logistics_company": logistics_company,
            "tracking_no": tracking_no,
            "shipping_cost": "12.00",
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "quantity": qty,
                }
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _create_sales_user(client, app, *, username: str = "sales_trk"):
    with app.app_context():
        emp = Employee(name="快递测试销售", status=1)
        db.session.add(emp)
        db.session.flush()

        role = db.session.query(Role).filter(Role.role_code == "sales").one()
        user = UserAccount(
            username=username,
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
        emp_id = emp.id
        db.session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Password123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return emp_id, {"Authorization": f"Bearer {token}"}


def test_order_list_tracking_unshipped_and_single_shipment(client, auth_headers):
    env = _seed_order_env(client, auth_headers)
    unshipped = _create_order(client, auth_headers, env, qty="2.0000", remark="unshipped")
    shipped = _create_order(client, auth_headers, env, qty="2.0000", remark="single-shipment")

    dn = _ship_self(
        client,
        auth_headers,
        order=shipped,
        warehouse_id=env["wh"]["id"],
        qty="2.0000",
        logistics_company="顺丰速运",
        tracking_no="SF100020003000",
    )

    resp = client.get("/api/v1/orders?page_size=20", headers=auth_headers)
    assert resp.status_code == 200, resp.get_json()
    by_id = {row["id"]: row for row in resp.get_json()["data"]["items"]}

    unshipped_row = by_id[unshipped["id"]]
    assert unshipped_row["tracking_nos"] == []
    assert unshipped_row["tracking_items"] == []
    assert unshipped_row["delivery_count"] == 0
    assert unshipped_row["signed_delivery_count"] == 0

    shipped_row = by_id[shipped["id"]]
    assert shipped_row["delivery_count"] == 1
    assert shipped_row["signed_delivery_count"] == 0
    assert shipped_row["tracking_nos"] == ["SF100020003000"]
    assert shipped_row["tracking_items"] == [
        {
            "delivery_id": dn["id"],
            "delivery_no": dn["delivery_no"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF100020003000",
            "status": "SHIPPED",
            "transit_state": "UNKNOWN",
            "latest_route_context": "",
            "latest_route_time": None,
            "is_terminal": False,
            "needs_sign_confirm": False,
        }
    ]


def test_order_list_tracking_multi_shipment_order_and_dedup(client, auth_headers):
    env = _seed_order_env(client, auth_headers)
    order = _create_order(client, auth_headers, env, qty="10.0000")

    dn1 = _ship_self(
        client,
        auth_headers,
        order=order,
        warehouse_id=env["wh"]["id"],
        qty="3.0000",
        logistics_company="顺丰速运",
        tracking_no="SF-MULTI-001",
    )
    sign_resp = client.patch(
        f"/api/v1/fulfillment/deliveries/{dn1['id']}/sign",
        headers=auth_headers,
    )
    assert sign_resp.status_code == 200, sign_resp.get_json()

    dn2 = _ship_self(
        client,
        auth_headers,
        order=order,
        warehouse_id=env["wh"]["id"],
        qty="3.0000",
        logistics_company="京东快递",
        tracking_no="JD-MULTI-002",
    )
    dn3 = _ship_self(
        client,
        auth_headers,
        order=order,
        warehouse_id=env["wh"]["id"],
        qty="2.0000",
        logistics_company="顺丰速运",
        tracking_no="  SF-MULTI-001  ",
    )
    _ship_self(
        client,
        auth_headers,
        order=order,
        warehouse_id=env["wh"]["id"],
        qty="2.0000",
        logistics_company="中通速运",
        tracking_no="   ",
    )

    resp = client.get("/api/v1/orders?page_size=20", headers=auth_headers)
    assert resp.status_code == 200, resp.get_json()
    by_id = {row["id"]: row for row in resp.get_json()["data"]["items"]}
    row = by_id[order["id"]]

    assert row["delivery_count"] == 4
    assert row["signed_delivery_count"] == 1
    assert row["sign_progress"] == "PARTIAL_SIGNED"
    assert row["tracking_nos"] == ["SF-MULTI-001", "JD-MULTI-002"]
    assert row["tracking_items"] == [
        {
            "delivery_id": dn1["id"],
            "delivery_no": dn1["delivery_no"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-MULTI-001",
            "status": "SIGNED",
            "transit_state": "UNKNOWN",
            "latest_route_context": "",
            "latest_route_time": None,
            "is_terminal": False,
            "needs_sign_confirm": False,
        },
        {
            "delivery_id": dn2["id"],
            "delivery_no": dn2["delivery_no"],
            "logistics_company": "京东快递",
            "tracking_no": "JD-MULTI-002",
            "status": "SHIPPED",
            "transit_state": "UNKNOWN",
            "latest_route_context": "",
            "latest_route_time": None,
            "is_terminal": False,
            "needs_sign_confirm": False,
        },
        {
            "delivery_id": dn3["id"],
            "delivery_no": dn3["delivery_no"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-MULTI-001",
            "status": "SHIPPED",
            "transit_state": "UNKNOWN",
            "latest_route_context": "",
            "latest_route_time": None,
            "is_terminal": False,
            "needs_sign_confirm": False,
        },
    ]


def test_order_list_tracking_drop_ship_isolates_supplier_for_sales(client, auth_headers, app):
    env = _seed_order_env(client, auth_headers)
    sales_emp_id, sales_headers = _create_sales_user(client, app)
    order = _create_order(client, auth_headers, env, qty="2.0000", employee_id=sales_emp_id)

    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": 0,
            "delivery_type": "DROP_SHIP",
            "supplier_id": env["sup"]["id"],
            "logistics_company": "德邦快递",
            "tracking_no": "DB99887766",
            "shipping_cost": "18.00",
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "quantity": "2.0000",
                    "drop_ship_cost_price": "95.0000",
                }
            ],
        },
    )
    assert ship_resp.status_code == 201, ship_resp.get_json()
    dn = ship_resp.get_json()["data"]

    resp = client.get("/api/v1/orders?page_size=20", headers=sales_headers)
    assert resp.status_code == 200, resp.get_json()
    items = resp.get_json()["data"]["items"]
    assert [row["id"] for row in items] == [order["id"]]

    row = items[0]
    assert row["tracking_nos"] == ["DB99887766"]
    assert len(row["tracking_items"]) == 1
    item = row["tracking_items"][0]
    assert set(item.keys()) == {
        "delivery_id",
        "delivery_no",
        "logistics_company",
        "tracking_no",
        "status",
        "transit_state",
        "latest_route_context",
        "latest_route_time",
        "is_terminal",
        "needs_sign_confirm",
    }
    assert item == {
        "delivery_id": dn["id"],
        "delivery_no": dn["delivery_no"],
        "logistics_company": "德邦快递",
        "tracking_no": "DB99887766",
        "status": "SHIPPED",
        "transit_state": "UNKNOWN",
        "latest_route_context": "",
        "latest_route_time": None,
        "is_terminal": False,
        "needs_sign_confirm": False,
    }
    for forbidden in ("supplier_id", "supplier_name", "delivery_type"):
        assert forbidden not in item
    assert "绝密代发工厂" not in json.dumps(row, ensure_ascii=False)


def test_order_list_keyword_search_matches_partial_tracking_no(client, auth_headers):
    env = _seed_order_env(client, auth_headers)
    order_match = _create_order(client, auth_headers, env, qty="4.0000")
    order_other = _create_order(client, auth_headers, env, qty="2.0000")
    _create_order(client, auth_headers, env, qty="1.0000")

    _ship_self(
        client,
        auth_headers,
        order=order_match,
        warehouse_id=env["wh"]["id"],
        qty="2.0000",
        logistics_company="中通速运",
        tracking_no="ZT202612310001",
    )
    _ship_self(
        client,
        auth_headers,
        order=order_match,
        warehouse_id=env["wh"]["id"],
        qty="2.0000",
        logistics_company="京东快递",
        tracking_no="JD202612318888",
    )
    _ship_self(
        client,
        auth_headers,
        order=order_other,
        warehouse_id=env["wh"]["id"],
        qty="2.0000",
        logistics_company="顺丰速运",
        tracking_no="SF202612319999",
    )

    resp_first = client.get("/api/v1/orders?keyword=12310001", headers=auth_headers)
    assert resp_first.status_code == 200, resp_first.get_json()
    assert [row["id"] for row in resp_first.get_json()["data"]["items"]] == [order_match["id"]]

    resp_second = client.get("/api/v1/orders?keyword=jd2026123188", headers=auth_headers)
    assert resp_second.status_code == 200, resp_second.get_json()
    assert [row["id"] for row in resp_second.get_json()["data"]["items"]] == [order_match["id"]]

    resp_other = client.get("/api/v1/orders?keyword=319999", headers=auth_headers)
    assert resp_other.status_code == 200, resp_other.get_json()
    assert [row["id"] for row in resp_other.get_json()["data"]["items"]] == [order_other["id"]]
