"""Regression tests for P0 security (IDOR, global tenant write guard) and data integrity."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def test_idor_and_global_catalog_write_protection(client, auth_headers):
    # Create global SPU (super admin allowed)
    global_spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "全局共享透明质酸钠", "is_global": True},
    ).get_json()["data"]
    assert global_spu["company_id"] == 0

    # Tenant cannot modify or delete global SPU (company_id=0)
    assert (
        client.put(
            f"/api/v1/products/spus/{global_spu['id']}",
            headers=auth_headers,
            json={"product_name": "篡改名称"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/products/spus/{global_spu['id']}",
            headers=auth_headers,
        ).status_code
        == 404
    )

    # Create two employees + SELF-scoped sales user for emp2
    emp1 = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "销售甲",
            "gender": "男",
            "id_card": "110101199001011111",
            "phone": "13800138001",
            "address": "北京市朝阳区",
        },
    ).get_json()["data"]
    emp2 = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "销售乙",
            "gender": "女",
            "id_card": "110101199202022222",
            "phone": "13800138002",
            "address": "北京市海淀区",
        },
    ).get_json()["data"]
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "权限测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": global_spu["id"], "package_size": "1kg", "sku_code": "IDOR-SKU"},
    ).get_json()["data"]

    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "权限测试客户"},
    ).get_json()["data"]

    order_emp1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "employee_id": emp1["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "500.00"}],
        },
    ).get_json()["data"]

    # Create SELF user for emp2 with order:write perm (already auto-seeded)
    perms = client.get("/api/v1/auth/permissions", headers=auth_headers).get_json()["data"]
    perm = next(p for p in perms if p["perm_code"] == "order:write")
    role = client.post(
        "/api/v1/auth/roles",
        headers=auth_headers,
        json={"role_code": "self_sales", "role_name": "普通销售", "data_scope": "SELF"},
    ).get_json()["data"]
    client.post(
        f"/api/v1/auth/roles/{role['id']}/permissions",
        headers=auth_headers,
        json={"ids": [perm["id"]]},
    )
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_b",
            "password": "Password123!",
            "employee_id": emp2["id"],
            "data_scope": "SELF",
            "role_ids": [role["id"]],
        },
    )
    tok_b = client.post(
        "/api/v1/auth/login",
        json={"company_code": "XC001", "username": "sales_b", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    headers_b = {"Authorization": f"Bearer {tok_b}"}

    # emp2 must be blocked from viewing or cancelling emp1's order (IDOR -> 403)
    assert client.get(f"/api/v1/orders/{order_emp1['id']}", headers=headers_b).status_code == 403
    assert client.patch(f"/api/v1/orders/{order_emp1['id']}/cancel", headers=headers_b).status_code == 403


def test_partial_ship_cumulative_return_limit_and_delete_order_count(client, auth_headers):
    future_expire = (date.today() + timedelta(days=200)).isoformat()
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "一致性测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "一致性测试店", "platform": "1688"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-INT", "warehouse_name": "一致性仓"},
    ).get_json()["data"]
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-INT-01", "supplier_name": "一致性供应商"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "一致性原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg", "sku_code": "INT-1KG"},
    ).get_json()["data"]
    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": supplier["id"],
            "batch_no": "LOT-INT",
            "qty": "20",
            "purchase_price": "100.00",
            "expire_date": future_expire,
        },
    )
    assert inbound.status_code == 201
    batch_url = f"/api/v1/inventory/batches/{inbound.get_json()['data']['id']}"
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "一致性客户"},
    ).get_json()["data"]

    # Order 1: 未收款未发货订单软删 -> customer.order_count 回滚为 0
    # （已收款订单受财务流水保护不允许删除，删除拦截另有专门用例）
    o_del = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-INT-001",
            "paid": False,
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    assert client.delete(f"/api/v1/orders/{o_del['id']}", headers=auth_headers).status_code == 200
    c_after_del = client.get(
        f"/api/v1/partners/customers/{customer['id']}", headers=auth_headers
    ).get_json()["data"]
    assert c_after_del["order_count"] == 0

    # Order 2: qty 5 -> partial ship 2 keeps order_status != DELIVERED; ship remaining 3 -> DELIVERED
    o2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-INT-002",
            "items": [{"sku_id": sku["id"], "quantity": "5", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    item_id = o2["items"][0]["id"]

    partial_shipment = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": wh["id"],
            "logistics_company": "中通速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": item_id, "quantity": "2"}],
        },
    )
    assert partial_shipment.status_code == 201
    order_url = f"/api/v1/orders/{o2['id']}"
    o2_mid = client.get(order_url, headers=auth_headers).get_json()["data"]
    assert o2_mid["order_status"] != "DELIVERED"

    batch_before = client.get(batch_url, headers=auth_headers).get_json()["data"]
    excess_shipment = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": wh["id"],
            "logistics_company": "中通速运",
            "shipping_cost": "10.00",
            "items": [
                {"order_item_id": item_id, "quantity": "2"},
                {"order_item_id": item_id, "quantity": "2"},
            ],
        },
    )
    assert excess_shipment.status_code == 400
    assert client.get(order_url, headers=auth_headers).get_json()["data"] == o2_mid
    assert client.get(batch_url, headers=auth_headers).get_json()["data"] == batch_before

    # Attempting to return 3 when only 2 were shipped must fail
    bad_ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": wh["id"],
            "items": [{"order_item_id": item_id, "return_qty": "3", "return_type": 1, "quality_status": 1}],
        },
    )
    assert bad_ret.status_code == 400

    # Return 2 succeeds, then a second return of 1 must fail (cumulative check)
    ok_ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": wh["id"],
            "items": [{"order_item_id": item_id, "return_qty": "2", "return_type": 1, "quality_status": 1}],
        },
    )
    assert ok_ret.status_code == 201

    dup_ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": wh["id"],
            "items": [{"order_item_id": item_id, "return_qty": "1", "return_type": 1, "quality_status": 1}],
        },
    )
    assert dup_ret.status_code == 400

    split_shipment = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": wh["id"],
            "logistics_company": "中通速运",
            "shipping_cost": "0.00",
            "items": [
                {"order_item_id": item_id, "quantity": "1"},
                {"order_item_id": item_id, "quantity": "2"},
            ],
        },
    )
    assert split_shipment.status_code == 201
    lines = split_shipment.get_json()["data"]["items"]
    assert [(line["order_item_id"], Decimal(line["quantity"])) for line in lines] == [
        (item_id, Decimal("1")),
        (item_id, Decimal("2")),
    ]
    delivered_order = client.get(order_url, headers=auth_headers).get_json()["data"]
    assert delivered_order["order_status"] == "DELIVERED"
