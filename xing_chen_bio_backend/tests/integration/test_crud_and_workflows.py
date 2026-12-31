"""Integration tests covering RBAC, Org/Product/Partner CRUD, DROP_SHIP, merge, and state flows."""

from __future__ import annotations

from datetime import date, timedelta


def _ensure_entity_id(client, auth_headers, name: str = "默认测试主体") -> int:
    rows = client.get("/api/v1/org/entities", headers=auth_headers).get_json()["data"]
    if rows:
        return int(rows[0]["id"])
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": name},
    ).get_json()["data"]
    return int(ent["id"])


def test_rbac_user_role_permission_flow(client, auth_headers):
    perms = client.get("/api/v1/auth/permissions", headers=auth_headers).get_json()["data"]
    perm = next(p for p in perms if p["perm_code"] == "order:write")
    role = client.post(
        "/api/v1/auth/roles",
        headers=auth_headers,
        json={"role_code": "sales_rep", "role_name": "销售专员", "data_scope": "SELF"},
    ).get_json()["data"]
    assign_perm = client.post(
        f"/api/v1/auth/roles/{role['id']}/permissions",
        headers=auth_headers,
        json={"ids": [perm["id"]]},
    )
    assert assign_perm.status_code == 200

    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "王业务",
            "gender": "男",
            "id_card": "320101199303033333",
            "phone": "13700137000",
            "address": "江苏省南京市",
        },
    ).get_json()["data"]
    user = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_wang",
            "password": "Password123!",
            "employee_id": emp["id"],
            "data_scope": "SELF",
            "role_ids": [role["id"]],
        },
    ).get_json()["data"]
    assert user["username"] == "sales_wang"

    # Login as the new RBAC user and verify claims
    login = client.post(
        "/api/v1/auth/login",
        json={ "username": "sales_wang", "password": "Password123!"},
    )
    assert login.status_code == 200
    u_data = login.get_json()["data"]["user"]
    assert "sales_rep" in u_data["roles"]
    assert "order:write" in u_data["permissions"]


def test_drop_ship_customer_merge_and_brush_settle(client, auth_headers):
    # Setup shop, supplier, SPU, SKU
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "星尘抖音小店", "platform": "DOUYIN"},
    ).get_json()["data"]
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-SD-01", "supplier_name": "山东直发原料厂"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "烟酰胺原料", "cas_no": "98-92-0"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "25kg/桶", "sku_code": "NIA-25KG"},
    ).get_json()["data"]

    # Create two duplicate-like customers & merge c2 -> c1
    c1 = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "上海主客户", "phone": "13600136001"},
    ).get_json()["data"]
    c2 = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "上海重复客户", "phone": "13600136002"},
    ).get_json()["data"]

    # Place order on c2, then merge c2 into c1
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": c2["id"],
            "platform_order_no": "DY-2026-0001",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "2000.00"}],
        },
    ).get_json()["data"]

    merge_resp = client.post(
        "/api/v1/partners/customers/merge",
        headers=auth_headers,
        json={"source_customer_ids": [c2["id"]], "target_customer_id": c1["id"]},
    )
    assert merge_resp.status_code == 200
    assert merge_resp.get_json()["data"]["target_order_count"] == 1

    # DROP_SHIP delivery (no warehouse batch deduction, supplier_id required)
    dn_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": supplier["id"],
            "logistics_company": "德邦快递",
            "tracking_no": "DPK99887766",
            "shipping_cost": "80.00",
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "quantity": "1",
                    "drop_ship_cost_price": "1200.00",
                }
            ],
        },
    )
    assert dn_resp.status_code == 201
    dn = dn_resp.get_json()["data"]
    assert dn["batch_allocations"][0]["batch_id"] is None

    # Sign delivery & finish order
    assert client.patch(f"/api/v1/fulfillment/deliveries/{dn['id']}/sign", headers=auth_headers).status_code == 200
    assert client.patch(f"/api/v1/orders/{order['id']}/finish", headers=auth_headers).status_code == 200

    # Sample order lifecycle（打样寄出会真实扣减库存，需先备货并指定仓库）
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-SAMPLE", "warehouse_name": "打样仓"},
    ).get_json()["data"]
    assert client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": supplier["id"],
            "qty": "1",
            "purchase_price": "1200.00",
            "expire_date": "2028-01-01",
        },
    ).status_code == 201
    sample = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": c1["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku["id"], "quantity": "0.1000"}],
        },
    ).get_json()["data"]
    upd_sample = client.patch(
        f"/api/v1/fulfillment/samples/{sample['id']}/status",
        headers=auth_headers,
        json={"status": "SHIPPED", "logistics_company": "顺丰", "tracking_no": "SF0001"},
    )
    assert upd_sample.status_code == 200
    assert upd_sample.get_json()["data"]["status"] == "SHIPPED"

    # Brush order cost record & settlement
    brush_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": c1["id"],
            "platform_order_no": "DY-BRUSH-0001",
            "order_type": "BRUSH",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    cost = client.post(
        "/api/v1/orders/brush-costs",
        headers=auth_headers,
        json={
            "order_id": brush_order["id"],
            "principal_amount": "100.00",
            "commission_amount": "15.00",
            "shipping_cost": "5.00",
        },
    ).get_json()["data"]
    assert cost["total_cost"] == "120.00"
    settled = client.patch(f"/api/v1/orders/brush-costs/{cost['id']}/settle", headers=auth_headers)
    assert settled.status_code == 200
    assert settled.get_json()["data"]["pay_status"] == 1

    # SKU velocity report should include NIA-25KG
    vel = client.get("/api/v1/reports/sku-velocity", headers=auth_headers).get_json()["data"]
    assert len(vel) == 1
    assert vel[0]["sku_code"] == "NIA-25KG"


def test_supplier_taxpayer_type_crud_and_filter(client, auth_headers):
    """Suppliers support GENERAL / SMALL_SCALE taxpayer_type on create, update, and filter."""
    # Default should be GENERAL
    resp1 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-TAX-01", "supplier_name": "华东一般纳税人原料厂"},
    )
    assert resp1.status_code == 201
    sup_general = resp1.get_json()["data"]
    assert sup_general["taxpayer_type"] == "GENERAL"

    # Explicit SMALL_SCALE
    resp2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-TAX-02", "supplier_name": "城南小规模贸易商行", "taxpayer_type": "SMALL_SCALE"},
    )
    assert resp2.status_code == 201
    sup_small = resp2.get_json()["data"]
    assert sup_small["taxpayer_type"] == "SMALL_SCALE"

    # Invalid value rejected
    bad = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-TAX-03", "supplier_name": "非法资质厂", "taxpayer_type": "UNKNOWN"},
    )
    assert bad.status_code == 422

    # Filter by taxpayer_type
    only_small = client.get(
        "/api/v1/partners/suppliers?taxpayer_type=SMALL_SCALE", headers=auth_headers
    ).get_json()["data"]["items"]
    assert [item["id"] for item in only_small] == [sup_small["id"]]

    # Update taxpayer_type from GENERAL -> SMALL_SCALE
    upd = client.put(
        f"/api/v1/partners/suppliers/{sup_general['id']}",
        headers=auth_headers,
        json={"taxpayer_type": "SMALL_SCALE"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["data"]["taxpayer_type"] == "SMALL_SCALE"

    all_small = client.get(
        "/api/v1/partners/suppliers?taxpayer_type=SMALL_SCALE", headers=auth_headers
    ).get_json()["data"]["items"]
    assert {item["id"] for item in all_small} == {sup_general["id"], sup_small["id"]}


def test_orders_list_pagination_default_10_and_allowed_sizes(client, auth_headers):
    """GET /api/v1/orders defaults to page_size=10 and supports 10, 20, 50, 100."""
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "分页测试店铺", "platform": "OFFLINE"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "分页测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "PAGE-SKU-01"},
    ).get_json()["data"]

    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "分页测试客户"},
    ).get_json()["data"]

    for idx in range(12):
        resp = client.post(
            "/api/v1/orders",
            headers=auth_headers,
            json={
                "shop_id": shop["id"],
                "customer_id": customer["id"],
                "platform_order_no": f"PG-{idx + 1}",
                "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "10.00"}],
            },
        )
        assert resp.status_code == 201

    # Default page_size should be 10
    page1 = client.get("/api/v1/orders", headers=auth_headers)
    assert page1.status_code == 200
    data1 = page1.get_json()["data"]
    assert len(data1["items"]) == 10
    assert data1["pagination"] == {"total": 12, "page": 1, "page_size": 10, "total_pages": 2}

    # Page 2 should have remaining 2 items
    page2 = client.get("/api/v1/orders?page=2", headers=auth_headers).get_json()["data"]
    assert len(page2["items"]) == 2
    assert page2["pagination"]["page_size"] == 10

    # Allowed page sizes: 10, 20, 50, 100
    for size in (10, 20, 50, 100):
        res = client.get(f"/api/v1/orders?page_size={size}", headers=auth_headers)
        assert res.status_code == 200
        payload = res.get_json()["data"]
        assert payload["pagination"]["page_size"] == size
        assert len(payload["items"]) == min(12, size)

    # Unsupported page_size should fail validation
    bad = client.get("/api/v1/orders?page_size=15", headers=auth_headers)
    assert bad.status_code == 422


def test_purchase_order_purchaser_from_current_user(client, auth_headers):
    """Creating a PO automatically sets purchaser_name and employee_id from current logged-in user."""
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-PO-01", "supplier_name": "采购人测试供应商"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-PO-01", "warehouse_name": "采购测试仓"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "采购测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "5kg/桶", "sku_code": "PO-SKU-01"},
    ).get_json()["data"]

    # Current auth_headers user is admin with employee_name="张经理"
    created = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": supplier["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku["id"], "quantity": "10", "unit_price": "88.50"}],
        },
    )
    assert created.status_code == 201
    po = created.get_json()["data"]
    assert po["employee_id"] is not None
    assert po["purchaser_name"] == "张经理"

    # Detail & list & keyword search by purchaser_name
    detail = client.get(f"/api/v1/purchases/{po['id']}", headers=auth_headers).get_json()["data"]
    assert detail["purchaser_name"] == "张经理"

    listed = client.get("/api/v1/purchases?keyword=张经理", headers=auth_headers).get_json()["data"]["items"]
    assert [row["id"] for row in listed] == [po["id"]]
    assert listed[0]["purchaser_name"] == "张经理"

    # User without linked employee_id falls back to username
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "buyer_no_emp",
            "password": "Password123!",
            "is_super_admin": 1,
            "data_scope": "COMPANY",
        },
    )
    token2 = client.post(
        "/api/v1/auth/login",
        json={ "username": "buyer_no_emp", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    headers2 = {"Authorization": f"Bearer {token2}"}

    po2 = client.post(
        "/api/v1/purchases",
        headers=headers2,
        json={
            "supplier_id": supplier["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "50.00"}],
        },
    ).get_json()["data"]
    assert po2["employee_id"] is None
    assert po2["purchaser_name"] == "buyer_no_emp"


def test_order_starts_paid_no_pending_and_includes_entity_names(client, auth_headers):
    """Orders start as PAID (no PENDING status) and return shop_name, customer_name, employee_name."""
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "星尘旗舰店", "platform": "TMALL"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "蓝海生物客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "玻尿酸原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/桶", "sku_code": "HA-1KG"},
    ).get_json()["data"]

    created = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "platform_order_no": "TM-2026-8888",
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "100.00"}],
        },
    )
    assert created.status_code == 201
    order = created.get_json()["data"]
    assert order["order_status"] == "PAID"
    assert order["pay_status"] == 1
    assert order["shop_name"] == "星尘旗舰店"
    assert order["customer_name"] == "蓝海生物客户"
    assert order["employee_name"] == "张经理"

    # PENDING status is no longer accepted as a filter
    bad_status = client.get("/api/v1/orders?order_status=PENDING", headers=auth_headers)
    assert bad_status.status_code == 422

    # List & detail both include enriched names
    listed = client.get("/api/v1/orders?order_status=PAID", headers=auth_headers).get_json()["data"]["items"]
    assert listed[0]["shop_name"] == "星尘旗舰店"
    assert listed[0]["customer_name"] == "蓝海生物客户"
    assert listed[0]["employee_name"] == "张经理"

    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["shop_name"] == "星尘旗舰店"
    assert detail["customer_name"] == "蓝海生物客户"
    assert detail["employee_name"] == "张经理"


def test_delivery_requires_logistics_company_enum_and_shipping_cost(client, auth_headers):
    """POST /api/v1/fulfillment/deliveries requires valid LogisticsCompany enum and shipping_cost."""
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "物流校验店", "platform": "OFFLINE"},
    ).get_json()["data"]
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-LOG-01", "supplier_name": "物流校验供应商"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "物流校验原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "LOG-SKU-01"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "物流校验客户"},
    ).get_json()["data"]
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    ).get_json()["data"]

    # Missing logistics_company -> 422
    r_no_company = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": supplier["id"],
            "shipping_cost": "18.00",
        },
    )
    assert r_no_company.status_code == 422

    # Invalid logistics_company -> 422
    r_bad_company = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": supplier["id"],
            "logistics_company": "圆通快递",
            "shipping_cost": "18.00",
        },
    )
    assert r_bad_company.status_code == 422

    # Missing shipping_cost -> 422
    r_no_cost = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": supplier["id"],
            "logistics_company": "中通速运",
        },
    )
    assert r_no_cost.status_code == 422

    # Valid logistics_company (中通速运) + shipping_cost -> 201
    r_ok = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": supplier["id"],
            "logistics_company": "中通速运",
            "shipping_cost": "18.00",
        },
    )
    assert r_ok.status_code == 201
    dn = r_ok.get_json()["data"]
    assert dn["logistics_company"] == "中通速运"
    assert dn["shipping_cost"] == "18.00"


def test_employee_profile_fields_restrict_update_and_forbid_delete(client, auth_headers):
    """Employees require all 5 profile fields with length checks, restrict edits, forbid delete, and allow admin resign."""
    # Missing required fields -> 422
    missing = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={"name": "缺字段"},
    )
    assert missing.status_code == 422

    # Invalid id_card length (not 18 chars) -> 422
    bad_id = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "李明",
            "gender": "男",
            "id_card": "14010119900101",
            "phone": "13800138000",
            "address": "山西省太原市小店区",
        },
    )
    assert bad_id.status_code == 422

    # Invalid phone length (not 11 digits) -> 422
    bad_phone = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "李明",
            "gender": "男",
            "id_card": "14010119900101123x",
            "phone": "1380013800",
            "address": "山西省太原市小店区",
        },
    )
    assert bad_phone.status_code == 422

    # Valid creation (lowercase trailing 'x' normalized to 'X')
    created = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "李明",
            "gender": "男",
            "id_card": "14010119900101123x",
            "phone": "13800138000",
            "address": "山西省太原市小店区",
        },
    )
    assert created.status_code == 201
    emp = created.get_json()["data"]
    assert emp["gender"] == "男"
    assert emp["id_card"] == "14010119900101123X"
    assert emp["address"] == "山西省太原市小店区"

    # Duplicate id_card rejected
    dup = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "重复身份证",
            "gender": "女",
            "id_card": "14010119900101123X",
            "phone": "13800138009",
            "address": "山西省太原市迎泽区",
        },
    )
    assert dup.status_code == 409

    # Updating phone (invalid length rejected) and valid phone/address succeeds
    upd_bad_phone = client.put(
        f"/api/v1/org/employees/{emp['id']}",
        headers=auth_headers,
        json={"phone": "12345"},
    )
    assert upd_bad_phone.status_code == 422

    upd_ok = client.put(
        f"/api/v1/org/employees/{emp['id']}",
        headers=auth_headers,
        json={"phone": "13900139000", "address": "山西省晋中市介休市"},
    )
    assert upd_ok.status_code == 200
    updated = upd_ok.get_json()["data"]
    assert updated["phone"] == "13900139000"
    assert updated["address"] == "山西省晋中市介休市"
    assert updated["name"] == "李明"

    # Updating immutable fields (name / id_card / gender) is rejected
    for forbidden_payload in (
        {"name": "改名"},
        {"id_card": "140101199001019999"},
        {"gender": "女"},
    ):
        upd_bad = client.put(
            f"/api/v1/org/employees/{emp['id']}",
            headers=auth_headers,
            json=forbidden_payload,
        )
        assert upd_bad.status_code == 422

    # Non-admin user cannot set employee status to resigned (403)
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "staff_user",
            "password": "Password123!",
            "is_super_admin": 0,
            "data_scope": "SELF",
        },
    )
    staff_token = client.post(
        "/api/v1/auth/login",
        json={ "username": "staff_user", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    non_admin_resign = client.patch(
        f"/api/v1/org/employees/{emp['id']}/status",
        headers={"Authorization": f"Bearer {staff_token}"},
        json={"status": 0},
    )
    assert non_admin_resign.status_code == 403

    # Admin can set employee to resigned (status=0) and back to active (status=1)
    admin_resign = client.patch(
        f"/api/v1/org/employees/{emp['id']}/status",
        headers=auth_headers,
        json={"status": 0},
    )
    assert admin_resign.status_code == 200
    assert admin_resign.get_json()["data"]["status"] == 0

    # Resigned employee cannot be assigned as shop manager
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "离职拦截测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    charge_resigned = client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"shop_id": shop["id"], "employee_id": emp["id"]},
    )
    assert charge_resigned.status_code == 400
    assert "离职员工不能设置为店铺负责人" in charge_resigned.get_json()["message"]

    # Deleting employee is forbidden
    del_resp = client.delete(f"/api/v1/org/employees/{emp['id']}", headers=auth_headers)
    assert del_resp.status_code == 400
    assert "不允许删除" in del_resp.get_json()["message"]


def test_sample_order_multiple_items_list_and_detail(client, auth_headers):
    """A single sample order supports multiple SKUs and returns enriched items in list and detail."""
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "打样测试店", "platform": "1688"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "多品打样客户"},
    ).get_json()["data"]
    spu1 = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "透明质酸钠"},
    ).get_json()["data"]
    spu2 = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "烟酰胺"},
    ).get_json()["data"]
    sku1 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu1["id"], "package_size": "1kg/袋", "sku_code": "SMP-HA-01"},
    ).get_json()["data"]
    sku2 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu2["id"], "package_size": "5kg/桶", "sku_code": "SMP-NIA-01"},
    ).get_json()["data"]

    created = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "sample_fee": "50.00",
            "remark": "双品寄样",
            "items": [
                {"sku_id": sku1["id"], "quantity": "0.1000"},
                {"sku_id": sku2["id"], "quantity": "0.2500"},
            ],
        },
    )
    assert created.status_code == 201
    sample = created.get_json()["data"]
    assert sample["item_count"] == 2
    assert len(sample["items"]) == 2
    assert [it["product_name"] for it in sample["items"]] == ["透明质酸钠", "烟酰胺"]
    assert [it["sku_code"] for it in sample["items"]] == ["SMP-HA-01", "SMP-NIA-01"]

    listed = client.get("/api/v1/fulfillment/samples", headers=auth_headers).get_json()["data"]["items"]
    assert listed[0]["id"] == sample["id"]
    assert listed[0]["item_count"] == 2
    assert [it["product_name"] for it in listed[0]["items"]] == ["透明质酸钠", "烟酰胺"]

    detail = client.get(f"/api/v1/fulfillment/samples/{sample['id']}", headers=auth_headers).get_json()["data"]
    assert detail["shop_name"] == "打样测试店"
    assert detail["customer_name"] == "多品打样客户"
    assert detail["item_count"] == 2
    assert len(detail["items"]) == 2


def test_factory_customer_requires_business_fields(client, auth_headers):
    """Factory customers require license_name, credit_code, contact_person, phone; individual customers do not."""
    # Factory customer missing required fields -> 422
    bad = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 1, "customer_name": "缺资料工厂"},
    )
    assert bad.status_code == 422
    assert "营业执照全称" in bad.get_json()["message"]

    # Factory customer missing only phone -> 422
    bad2 = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 1,
            "customer_name": "缺电话工厂",
            "license_name": "缺电话生物科技有限公司",
            "credit_code": "91140100MA0K000001",
            "contact_person": "赵总",
        },
    )
    assert bad2.status_code == 422
    assert "联系电话" in bad2.get_json()["message"]

    # Complete factory customer -> 201
    ok_factory = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 1,
            "customer_name": "星河生物工厂",
            "license_name": "星河生物科技有限公司",
            "credit_code": "91140100MA0K000002",
            "contact_person": "赵总",
            "phone": "13800138888",
        },
    )
    assert ok_factory.status_code == 201

    # Individual customer without business fields -> 201
    ok_person = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "个体研发客户"},
    )
    assert ok_person.status_code == 201


def test_purchase_receive_requires_tracking_goods_spec_and_weight(client, auth_headers):
    """Purchase inbound (partial or full) requires tracking_no, goods_name, spec, and weight."""
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-REC-01", "supplier_name": "入库校验供应商"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-REC-01", "warehouse_name": "入库校验仓"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "胶原蛋白肽"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "25kg/桶", "sku_code": "COL-25KG"},
    ).get_json()["data"]
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": supplier["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku["id"], "quantity": "4", "unit_price": "500.00"}],
        },
    ).get_json()["data"]
    item_id = po["items"][0]["id"]

    # Missing tracking_no -> 422
    no_tracking = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "items": [
                {
                    "purchase_item_id": item_id,
                    "inbound_qty": "4",
                    "batch_no": "LOT-COL-01",
                    "goods_name": "胶原蛋白肽",
                    "spec": "25kg/桶",
                    "weight": "100.00",
                }
            ]
        },
    )
    assert no_tracking.status_code == 422

    # Missing goods_name / spec / weight -> 422
    for bad_item in (
        {"purchase_item_id": item_id, "inbound_qty": "4", "batch_no": "LOT-COL-01", "spec": "25kg/桶", "weight": "100"},
        {"purchase_item_id": item_id, "inbound_qty": "4", "batch_no": "LOT-COL-01", "goods_name": "胶原蛋白肽", "weight": "100"},
        {"purchase_item_id": item_id, "inbound_qty": "4", "batch_no": "LOT-COL-01", "goods_name": "胶原蛋白肽", "spec": "25kg/桶"},
        {"purchase_item_id": item_id, "inbound_qty": "4", "batch_no": "LOT-COL-01", "goods_name": "胶原蛋白肽", "spec": "25kg/桶", "weight": "0"},
    ):
        resp_bad = client.post(
            f"/api/v1/purchases/{po['id']}/receive",
            headers=auth_headers,
            json={"tracking_no": "SF99887766", "items": [bad_item]},
        )
        assert resp_bad.status_code == 422

    # Full inbound with all required fields -> 200 and persisted onto batch
    ok_rec = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF99887766",
            "items": [
                {
                    "purchase_item_id": item_id,
                    "inbound_qty": "4",
                    "batch_no": "LOT-COL-01",
                    "goods_name": "胶原蛋白肽",
                    "spec": "25kg/桶",
                    "weight": "100.50",
                }
            ],
        },
    )
    assert ok_rec.status_code == 200
    rec_data = ok_rec.get_json()["data"]
    assert rec_data["purchase_order"]["status"] == 3  # ALL_INBOUND
    batch = rec_data["received_batches"][0]
    assert batch["tracking_no"] == "SF99887766"
    assert batch["goods_name"] == "胶原蛋白肽"
    assert batch["spec"] == "25kg/桶"
    assert float(batch["weight"]) == 100.5

    # Detail returns enriched SKU name/spec and persisted batch receipt fields
    detail = client.get(f"/api/v1/purchases/{po['id']}", headers=auth_headers).get_json()["data"]
    assert detail["items"][0]["product_name"] == "胶原蛋白肽"
    assert detail["items"][0]["package_size"] == "25kg/桶"
    assert detail["batches"][0]["tracking_no"] == "SF99887766"


def test_order_requires_customer_and_platform_order_no_for_platform_shop(client, auth_headers):
    """Creating a sales order requires customer_id, and requires platform_order_no when shop is a platform."""
    eid = _ensure_entity_id(client, auth_headers)
    platform_shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "阿里1688旗舰店", "platform": "1688"},
    ).get_json()["data"]
    offline_shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "线下大客户部", "platform": "OFFLINE"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "订单必填校验客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "订单校验原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "ORD-REQ-01"},
    ).get_json()["data"]

    # 1. Missing customer_id -> 422
    no_customer = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": offline_shop["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    )
    assert no_customer.status_code == 422

    # 2. Platform shop without platform_order_no (or whitespace only) -> 422
    for empty_no in ("", "   "):
        no_plat_no = client.post(
            "/api/v1/orders",
            headers=auth_headers,
            json={
                "shop_id": platform_shop["id"],
                "customer_id": customer["id"],
                "platform_order_no": empty_no,
                "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
            },
        )
        assert no_plat_no.status_code == 422

    # 3. Platform shop with customer_id and platform_order_no -> 201
    ok_platform = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": platform_shop["id"],
            "customer_id": customer["id"],
            "platform_order_no": " 1688-ORDER-999 ",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    )
    assert ok_platform.status_code == 201
    assert ok_platform.get_json()["data"]["platform_order_no"] == "1688-ORDER-999"

    # 4. Offline shop with customer_id and WITHOUT platform_order_no -> 201
    ok_offline = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": offline_shop["id"],
            "customer_id": customer["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    )
    assert ok_offline.status_code == 201
    assert ok_offline.get_json()["data"]["platform_order_no"] == ""


def test_full_and_partial_shipments_same_warehouse_and_dropship_record_exact_items(
    client, auth_headers
):
    """Support full shipment, same-warehouse partial shipments, and drop-ship partial shipments, recording exact items per batch."""
    future_expire = (date.today() + timedelta(days=200)).isoformat()
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "分批发货测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh1 = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-SP-1", "warehouse_name": "杭州一号仓"},
    ).get_json()["data"]
    sup1 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-SP-01", "supplier_name": "华南代发原料厂"},
    ).get_json()["data"]
    sup2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-SP-02", "supplier_name": "华东代发原料厂"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "分批收货客户"},
    ).get_json()["data"]

    spu_a = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "烟酰胺原料"},
    ).get_json()["data"]
    sku_a = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu_a["id"], "package_size": "25kg/桶", "sku_code": "SP-NIA-25"},
    ).get_json()["data"]
    spu_b = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "透明质酸钠"},
    ).get_json()["data"]
    sku_b = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu_b["id"], "package_size": "1kg/袋", "sku_code": "SP-HA-1"},
    ).get_json()["data"]

    # Stock WH-SP-1 for both SKUs
    for sku_id, lot_no, qty in ((sku_a["id"], "LOT-NIA-01", "20"), (sku_b["id"], "LOT-HA-01", "20")):
        resp = client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": wh1["id"],
                "supplier_id": sup1["id"],
                "sku_id": sku_id,
                "batch_no": lot_no,
                "qty": qty,
                "purchase_price": "100.00",
                "expire_date": future_expire,
            },
        )
        assert resp.status_code == 201

    # --- Scenario 1: 整单发货 (SELF full order) ---
    full_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [
                {"sku_id": sku_a["id"], "quantity": "2", "unit_price": "200.00"},
                {"sku_id": sku_b["id"], "quantity": "3", "unit_price": "300.00"},
            ],
        },
    ).get_json()["data"]
    full_ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": full_order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh1["id"],
            "logistics_company": "中通速运",
            "tracking_no": "ZT-FULL-01",
            "shipping_cost": "35.00",
        },
    )
    assert full_ship.status_code == 201
    full_dn = full_ship.get_json()["data"]
    assert full_dn["all_shipped"] is True
    assert full_dn["order_status"] == "DELIVERED"
    assert full_dn["warehouse_name"] == "杭州一号仓"
    assert len(full_dn["items"]) == 2
    assert "烟酰胺原料(25kg/桶) × 2kg" in full_dn["items_summary"]
    assert "透明质酸钠(1kg/袋) × 3kg" in full_dn["items_summary"]

    # --- Scenario 2: 同一个仓库分批发货 + 代发分批发货 on the same multi-SKU order ---
    split_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [
                {"sku_id": sku_a["id"], "quantity": "5", "unit_price": "200.00"},
                {"sku_id": sku_b["id"], "quantity": "4", "unit_price": "300.00"},
            ],
        },
    ).get_json()["data"]
    item_a_id = split_order["items"][0]["id"]
    item_b_id = split_order["items"][1]["id"]

    # Batch 1: WH-SP-1 ships 2 of SKU A
    b1 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": split_order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh1["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-BATCH-1",
            "shipping_cost": "20.00",
            "remark": "同仓第1批",
            "items": [{"order_item_id": item_a_id, "quantity": "2", "remark": "先发2桶现货"}],
        },
    )
    assert b1.status_code == 201
    b1_data = b1.get_json()["data"]
    assert b1_data["all_shipped"] is False
    assert b1_data["ship_progress"] == "PARTIAL"
    assert b1_data["items"][0]["product_name"] == "烟酰胺原料"
    assert b1_data["items"][0]["batch_nos"] == "LOT-NIA-01"
    assert b1_data["items"][0]["remark"] == "先发2桶现货"

    # Partially shipped order cannot be cancelled directly
    assert (
        client.patch(f"/api/v1/orders/{split_order['id']}/cancel", headers=auth_headers).status_code
        == 400
    )

    # Batch 2: SAME warehouse WH-SP-1 ships remaining 3 of SKU A
    b2 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": split_order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh1["id"],
            "logistics_company": "德邦快递",
            "tracking_no": "DB-BATCH-2",
            "shipping_cost": "25.00",
            "remark": "同仓第2批",
            "items": [{"order_item_id": item_a_id, "quantity": "3", "remark": "同仓补齐剩余3桶"}],
        },
    )
    assert b2.status_code == 201
    assert b2.get_json()["data"]["all_shipped"] is False

    # Batch 3: Drop-ship batch 1 from sup1 ships 1 of SKU B
    b3 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": split_order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": sup1["id"],
            "logistics_company": "京东快递",
            "tracking_no": "JD-DS-1",
            "shipping_cost": "15.00",
            "remark": "代发第1批",
            "items": [
                {
                    "order_item_id": item_b_id,
                    "quantity": "1",
                    "drop_ship_cost_price": "180.00",
                    "remark": "华南厂先代发1kg",
                }
            ],
        },
    )
    assert b3.status_code == 201
    b3_data = b3.get_json()["data"]
    assert b3_data["supplier_name"] == "华南代发原料厂"
    assert b3_data["all_shipped"] is False
    assert float(b3_data["items"][0]["drop_ship_cost_price"]) == 180.0

    # Batch 4: Drop-ship batch 2 from sup2 ships remaining 3 of SKU B -> order becomes DELIVERED
    b4 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": split_order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": sup2["id"],
            "logistics_company": "中通快运",
            "tracking_no": "ZT-DS-2",
            "shipping_cost": "30.00",
            "remark": "代发第2批",
            "items": [
                {
                    "order_item_id": item_b_id,
                    "quantity": "3",
                    "drop_ship_cost_price": "175.00",
                    "remark": "华东厂发尾数3kg",
                }
            ],
        },
    )
    assert b4.status_code == 201
    b4_data = b4.get_json()["data"]
    assert b4_data["all_shipped"] is True
    assert b4_data["order_status"] == "DELIVERED"

    # Order detail records all 4 batches with exact items, progress, and remarks
    detail = client.get(f"/api/v1/orders/{split_order['id']}", headers=auth_headers).get_json()[
        "data"
    ]
    assert detail["order_status"] == "DELIVERED"
    assert detail["ship_progress"] == "FULL"
    assert detail["delivery_count"] == 4
    assert [d["batch_seq"] for d in detail["deliveries"]] == [1, 2, 3, 4]
    assert [d["items"][0]["remark"] for d in detail["deliveries"]] == [
        "先发2桶现货",
        "同仓补齐剩余3桶",
        "华南厂先代发1kg",
        "华东厂发尾数3kg",
    ]
    assert float(detail["items"][0]["shipped_qty"]) == 5.0
    assert float(detail["items"][0]["remaining_qty"]) == 0.0
    assert float(detail["items"][1]["shipped_qty"]) == 4.0
    assert float(detail["items"][1]["remaining_qty"]) == 0.0

    # Delivery list & detail endpoints also return enriched items_summary and items
    listed = client.get(
        f"/api/v1/fulfillment/deliveries?order_id={split_order['id']}", headers=auth_headers
    ).get_json()["data"]["items"]
    assert len(listed) == 4
    assert all(row["items_summary"] for row in listed)

    dn_detail = client.get(
        f"/api/v1/fulfillment/deliveries/{b3_data['id']}", headers=auth_headers
    ).get_json()["data"]
    assert dn_detail["order_no"] == split_order["order_no"]
    assert dn_detail["customer_name"] == "分批收货客户"
    assert dn_detail["items"][0]["product_name"] == "透明质酸钠"
    assert dn_detail["items"][0]["remark"] == "华南厂先代发1kg"


def test_batch_split_delivery_warehouse_and_dropship_in_one_order(client, auth_headers):
    """POST /api/v1/fulfillment/deliveries/batch ships product A from warehouse and product B via drop-ship atomically."""
    future_expire = (date.today() + timedelta(days=200)).isoformat()
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "混合拆包测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-MIX-1", "warehouse_name": "华东主仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-MIX-01", "supplier_name": "广州代发工厂"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "混合发货客户"},
    ).get_json()["data"]

    spu_a = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "产品A-VC衍生物"},
    ).get_json()["data"]
    sku_a = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu_a["id"], "package_size": "5kg/桶", "sku_code": "MIX-A-5KG"},
    ).get_json()["data"]
    spu_b = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "产品B-熊果苷"},
    ).get_json()["data"]
    sku_b = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu_b["id"], "package_size": "1kg/袋", "sku_code": "MIX-B-1KG"},
    ).get_json()["data"]

    # Only stock Product A (qty 5) in WH-MIX-1; Product B has NO warehouse stock (must drop-ship)
    batch_a = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "supplier_id": sup["id"],
            "sku_id": sku_a["id"],
            "batch_no": "LOT-MIX-A",
            "qty": "5",
            "purchase_price": "120.00",
            "expire_date": future_expire,
        },
    )
    assert batch_a.status_code == 201

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [
                {"sku_id": sku_a["id"], "quantity": "3", "unit_price": "220.00"},
                {"sku_id": sku_b["id"], "quantity": "2", "unit_price": "350.00"},
            ],
        },
    ).get_json()["data"]
    item_a_id = order["items"][0]["id"]
    item_b_id = order["items"][1]["id"]

    # 1. Cumulative over-allocation across packages -> 400 and nothing persisted
    over_resp = client.post(
        "/api/v1/fulfillment/deliveries/batch",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "packages": [
                {
                    "delivery_type": "SELF",
                    "warehouse_id": wh["id"],
                    "logistics_company": "中通速运",
                    "shipping_cost": "15.00",
                    "items": [{"order_item_id": item_a_id, "quantity": "2"}],
                },
                {
                    "delivery_type": "DROP_SHIP",
                    "supplier_id": sup["id"],
                    "logistics_company": "顺丰速运",
                    "shipping_cost": "20.00",
                    "items": [{"order_item_id": item_a_id, "quantity": "2", "drop_ship_cost_price": "150.00"}],
                },
            ],
        },
    )
    assert over_resp.status_code == 400

    # 2. Stock shortage in package 2 rolls back package 1 atomically (zero deliveries persisted)
    short_resp = client.post(
        "/api/v1/fulfillment/deliveries/batch",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "packages": [
                {
                    "delivery_type": "DROP_SHIP",
                    "supplier_id": sup["id"],
                    "logistics_company": "顺丰速运",
                    "shipping_cost": "20.00",
                    "items": [{"order_item_id": item_b_id, "quantity": "2", "drop_ship_cost_price": "210.00"}],
                },
                {
                    "delivery_type": "SELF",
                    "warehouse_id": wh["id"],
                    "logistics_company": "中通速运",
                    "shipping_cost": "15.00",
                    "items": [{"order_item_id": item_b_id, "quantity": "1"}],  # exceeds + no stock
                },
            ],
        },
    )
    assert short_resp.status_code in {400, 409}
    assert (
        len(
            client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"][
                "deliveries"
            ]
        )
        == 0
    )

    # 3. Valid mixed batch: Product A from WH-MIX-1 + Product B drop-shipped by 广州代发工厂
    ok_resp = client.post(
        "/api/v1/fulfillment/deliveries/batch",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "packages": [
                {
                    "delivery_type": "SELF",
                    "warehouse_id": wh["id"],
                    "logistics_company": "中通速运",
                    "tracking_no": "ZT-MIX-A1",
                    "shipping_cost": "18.00",
                    "remark": "A产品自仓出库",
                    "items": [{"order_item_id": item_a_id, "quantity": "3", "remark": "华东主仓发3桶"}],
                },
                {
                    "delivery_type": "DROP_SHIP",
                    "supplier_id": sup["id"],
                    "logistics_company": "顺丰速运",
                    "tracking_no": "SF-MIX-B1",
                    "shipping_cost": "22.00",
                    "remark": "B产品工厂代发",
                    "items": [
                        {
                            "order_item_id": item_b_id,
                            "quantity": "2",
                            "drop_ship_cost_price": "210.00",
                            "remark": "广州厂直发2kg",
                        }
                    ],
                },
            ],
        },
    )
    assert ok_resp.status_code == 201
    res = ok_resp.get_json()["data"]
    assert res["all_shipped"] is True
    assert res["order_status"] == "DELIVERED"
    assert res["delivery_count"] == 2
    dn_self, dn_drop = res["deliveries"]
    assert dn_self["delivery_type"] == "SELF"
    assert dn_self["warehouse_name"] == "华东主仓"
    assert dn_self["items"][0]["product_name"] == "产品A-VC衍生物"
    assert dn_self["items"][0]["batch_nos"] == "LOT-MIX-A"
    assert dn_drop["delivery_type"] == "DROP_SHIP"
    assert dn_drop["supplier_name"] == "广州代发工厂"
    assert dn_drop["items"][0]["product_name"] == "产品B-熊果苷"
    assert float(dn_drop["items"][0]["drop_ship_cost_price"]) == 210.0

    # Order total shipping_cost = 18 + 22 = 40.00, 2 deliveries recorded
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["shipping_cost"] == "40.00"
    assert detail["delivery_count"] == 2
    assert detail["ship_progress"] == "FULL"


def test_order_detail_warehouse_stock_map_and_descriptive_shortage_error(client, auth_headers):
    """Order detail returns warehouse_stock_map and stock shortage error includes warehouse, product, and available qty."""
    future_expire = (date.today() + timedelta(days=200)).isoformat()
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "库存提示店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh1 = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-HINT-1", "warehouse_name": "介休一号仓"},
    ).get_json()["data"]
    wh2 = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-HINT-2", "warehouse_name": "太原二号仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-HINT-01", "supplier_name": "库存提示供应商"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "库存提示客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "人参提取物"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "RS-1KG"},
    ).get_json()["data"]

    # Stock 2kg in wh1, 0kg in wh2
    assert (
        client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": wh1["id"],
                "supplier_id": sup["id"],
                "sku_id": sku["id"],
                "batch_no": "LOT-RS-1",
                "qty": "2",
                "purchase_price": "100.00",
                "expire_date": future_expire,
            },
        ).status_code
        == 201
    )

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [{"sku_id": sku["id"], "quantity": "5", "unit_price": "200.00"}],
        },
    ).get_json()["data"]

    # Order detail includes warehouse_stock_map with wh1 = 2
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    wh_map = detail["warehouse_stock_map"]
    assert float(wh_map[str(wh1["id"])][str(sku["id"])]) == 2.0
    assert str(wh2["id"]) not in wh_map

    # Shipping 5 from wh1 (only 2 available) -> 409 with warehouse name, product name, available qty, shortage
    resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh1["id"],
            "logistics_company": "中通速运",
            "shipping_cost": "10.00",
        },
    )
    assert resp.status_code == 409
    body = resp.get_json()
    assert body["code"] == 40910
    assert "介休一号仓" in body["message"]
    assert "人参提取物" in body["message"]
    assert "当前可用 2kg" in body["message"]
    assert "尚缺 3kg" in body["message"]


def test_zero_stock_order_ship_available_first_then_purchase_and_ship_remaining(
    client, auth_headers
):
    """Trading-company flow: allow zero-stock order creation, ship in-stock items first, purchase out-of-stock items later, then ship remaining."""
    future_expire = (date.today() + timedelta(days=200)).isoformat()
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "贸易先发后补店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-TRD-1", "warehouse_name": "贸易中心仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-TRD-01", "supplier_name": "补货原料厂"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "贸易客户"},
    ).get_json()["data"]

    spu_in = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "现货原料A"},
    ).get_json()["data"]
    sku_in = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu_in["id"], "package_size": "1kg/袋", "sku_code": "TRD-IN-1"},
    ).get_json()["data"]
    spu_out = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "缺货原料B"},
    ).get_json()["data"]
    sku_out = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu_out["id"], "package_size": "5kg/桶", "sku_code": "TRD-OUT-5"},
    ).get_json()["data"]

    # Only SKU A has stock (5kg); SKU B has 0 stock
    assert (
        client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": wh["id"],
                "supplier_id": sup["id"],
                "sku_id": sku_in["id"],
                "batch_no": "LOT-TRD-A",
                "qty": "5",
                "purchase_price": "100.00",
                "expire_date": future_expire,
            },
        ).status_code
        == 201
    )

    # 1. Create order containing both in-stock SKU A and zero-stock SKU B -> 201
    order_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [
                {"sku_id": sku_in["id"], "quantity": "3", "unit_price": "180.00"},
                {"sku_id": sku_out["id"], "quantity": "2", "unit_price": "400.00"},
            ],
        },
    )
    assert order_resp.status_code == 201
    order = order_resp.get_json()["data"]
    item_a_id = order["items"][0]["id"]
    item_b_id = order["items"][1]["id"]

    # 2. Ship available SKU A first; SKU B remains unshipped waiting for purchase
    ship1 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh["id"],
            "logistics_company": "中通速运",
            "tracking_no": "ZT-TRD-01",
            "shipping_cost": "15.00",
            "remark": "现货A先发，B待采购入库后补发",
            "items": [{"order_item_id": item_a_id, "quantity": "3"}],
        },
    )
    assert ship1.status_code == 201
    assert ship1.get_json()["data"]["all_shipped"] is False
    assert ship1.get_json()["data"]["ship_progress"] == "PARTIAL"

    # 3. Purchase SKU B and receive it into the warehouse
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku_out["id"], "quantity": "2", "unit_price": "260.00"}],
        },
    ).get_json()["data"]
    rec = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-PO-TRD",
            "items": [
                {
                    "purchase_item_id": po["items"][0]["id"],
                    "inbound_qty": "2",
                    "batch_no": "LOT-TRD-B",
                    "goods_name": "缺货原料B",
                    "spec": "5kg/桶",
                    "weight": "10",
                }
            ],
        },
    )
    assert rec.status_code == 200

    # 4. Order detail now reflects SKU B available stock = 2 in wh
    mid_detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert mid_detail["ship_progress"] == "PARTIAL"
    assert float(mid_detail["warehouse_stock_map"][str(wh["id"])][str(sku_out["id"])]) == 2.0

    # 5. Ship remaining SKU B -> order transitions to DELIVERED (FULL)
    ship2 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-TRD-02",
            "shipping_cost": "25.00",
            "remark": "采购入库后补发原料B",
            "items": [{"order_item_id": item_b_id, "quantity": "2"}],
        },
    )
    assert ship2.status_code == 201
    assert ship2.get_json()["data"]["all_shipped"] is True
    assert ship2.get_json()["data"]["order_status"] == "DELIVERED"


def test_supplier_code_required_unique_and_searchable(client, auth_headers):
    """Creating a supplier requires non-blank unique supplier_code, and list supports searching by supplier_code."""
    # Missing or blank supplier_code -> 422
    for bad_payload in (
        {"supplier_name": "无编码供应商"},
        {"supplier_code": "   ", "supplier_name": "空格编码供应商"},
    ):
        resp = client.post("/api/v1/partners/suppliers", headers=auth_headers, json=bad_payload)
        assert resp.status_code == 422

    # Valid creation trims supplier_code -> 201
    ok1 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": " SUP-GZ-001 ", "supplier_name": "广州植提原料有限公司"},
    )
    assert ok1.status_code == 201
    sup1 = ok1.get_json()["data"]
    assert sup1["supplier_code"] == "SUP-GZ-001"

    # Duplicate supplier_code within same company -> 409
    dup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-GZ-001", "supplier_name": "重码供应商"},
    )
    assert dup.status_code == 409

    # Create second supplier and verify keyword search by supplier_code
    ok2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-SH-002", "supplier_name": "上海生物原料有限公司"},
    )
    assert ok2.status_code == 201
    sup2 = ok2.get_json()["data"]

    found = client.get(
        "/api/v1/partners/suppliers?keyword=SUP-SH-002", headers=auth_headers
    ).get_json()["data"]["items"]
    assert [row["id"] for row in found] == [sup2["id"]]

    # Updating supplier_code to a duplicate -> 409; updating to a new code -> 200
    assert (
        client.put(
            f"/api/v1/partners/suppliers/{sup2['id']}",
            headers=auth_headers,
            json={"supplier_code": "SUP-GZ-001"},
        ).status_code
        == 409
    )
    upd = client.put(
        f"/api/v1/partners/suppliers/{sup2['id']}",
        headers=auth_headers,
        json={"supplier_code": "SUP-SH-999"},
    )
    assert upd.status_code == 200
    assert upd.get_json()["data"]["supplier_code"] == "SUP-SH-999"


def test_inbound_no_rule_type_date_warehouse_seq_and_daily_reset(client, auth_headers):
    """Inbound no follows {TYPE}{YYYYMMDD}-{WH_CODE}-{SEQ:04d}, increments per warehouse/type/day, and resets next day."""
    wh_wk = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WK", "warehouse_name": "主仓"},
    ).get_json()["data"]
    wh_fq = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "FQ", "warehouse_name": "汾阳仓"},
    ).get_json()["data"]
    wh_jm = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "JM", "warehouse_name": "介休仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-INB-01", "supplier_name": "入库编号测试供应商"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "入库编号测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "25kg/桶", "sku_code": "INB-SKU-25"},
    ).get_json()["data"]

    # Preview does not consume sequence
    prev = client.get(
        f"/api/v1/inventory/inbound-no/preview?inbound_type=CG&warehouse_id={wh_wk['id']}&biz_date=2026-12-02",
        headers=auth_headers,
    ).get_json()["data"]
    assert prev["inbound_no"] == "CG20261202-WK-0001"

    # Two purchase receipts on 2026-12-02 for WK -> CG20261202-WK-0001 then CG20261202-WK-0002
    po1 = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "warehouse_id": wh_wk["id"],
            "items": [{"sku_id": sku["id"], "quantity": "10", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    rec1 = client.post(
        f"/api/v1/purchases/{po1['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-001",
            "biz_date": "2026-12-02",
            "items": [
                {
                    "purchase_item_id": po1["items"][0]["id"],
                    "inbound_qty": "4",
                    "goods_name": "入库编号测试原料",
                    "spec": "25kg/桶",
                    "weight": "100",
                }
            ],
        },
    )
    assert rec1.status_code == 200
    d1 = rec1.get_json()["data"]
    assert d1["inbound_no"] == "CG20261202-WK-0001"
    assert d1["received_batches"][0]["inbound_no"] == "CG20261202-WK-0001"
    assert d1["received_batches"][0]["batch_no"] == "LOT20261202-0001"
    assert d1["received_batches"][0]["batch_no"] != d1["received_batches"][0]["inbound_no"]

    rec2 = client.post(
        f"/api/v1/purchases/{po1['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-002",
            "biz_date": "2026-12-02",
            "items": [
                {
                    "purchase_item_id": po1["items"][0]["id"],
                    "inbound_qty": "6",
                    "goods_name": "入库编号测试原料",
                    "spec": "25kg/桶",
                    "weight": "150",
                }
            ],
        },
    )
    assert rec2.status_code == 200
    assert rec2.get_json()["data"]["inbound_no"] == "CG20261202-WK-0002"

    # Different warehouses on same day start at 0001 independently (FQ & JM)
    for wh_obj, expected in ((wh_fq, "CG20261202-FQ-0001"), (wh_jm, "CG20261202-JM-0001")):
        r = client.post(
            "/api/v1/inventory/inbound-no/next",
            headers=auth_headers,
            json={"inbound_type": "CG", "warehouse_id": wh_obj["id"], "biz_date": "2026-12-02"},
        )
        assert r.status_code == 201
        assert r.get_json()["data"]["inbound_no"] == expected

    # Different inbound types (XT, TH, SC) on WK same day start at 0001 independently
    for t_code in ("XT", "TH", "SC"):
        r = client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "inbound_type": t_code,
                "warehouse_id": wh_wk["id"],
                "sku_id": sku["id"],
                "supplier_id": sup["id"],
                "qty": "1",
                "purchase_price": "100.00",
                "biz_date": "2026-12-02",
            },
        )
        assert r.status_code == 201
        b = r.get_json()["data"]
        assert b["inbound_no"] == f"{t_code}20261202-WK-0001"
        assert b["inbound_type"] == t_code

    # Next day (2026-12-03) on WK automatically resets sequence to 0001
    next_day = client.post(
        "/api/v1/inventory/inbound-no/next",
        headers=auth_headers,
        json={"inbound_type": "CG", "warehouse_id": wh_wk["id"], "biz_date": "2026-12-03"},
    )
    assert next_day.status_code == 201
    assert next_day.get_json()["data"]["inbound_no"] == "CG20261203-WK-0001"


def test_shop_charge_single_active_per_shop_auto_deactivates_previous(client, auth_headers):
    """Each shop can only have one active person-in-charge; assigning a new one automatically deactivates the previous record."""
    eid = _ensure_entity_id(client, auth_headers)
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "单负责人测试店", "platform": "TMALL"},
    ).get_json()["data"]
    other_shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "另一店铺", "platform": "1688"},
    ).get_json()["data"]
    emp1 = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "负责人甲",
            "gender": "男",
            "id_card": "110101199101010011",
            "phone": "13800138111",
            "address": "北京市朝阳区1号",
        },
    ).get_json()["data"]
    emp2 = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "负责人乙",
            "gender": "女",
            "id_card": "110101199202020022",
            "phone": "13800138222",
            "address": "北京市朝阳区2号",
        },
    ).get_json()["data"]

    # Assign emp1 to shop and emp1 to other_shop
    c1 = client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"shop_id": shop["id"], "employee_id": emp1["id"], "start_date": "2026-12-01"},
    )
    assert c1.status_code == 201
    c1_data = c1.get_json()["data"]
    assert c1_data["is_valid"] == 1
    assert c1_data["deactivated_charge_ids"] == []

    c_other = client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"shop_id": other_shop["id"], "employee_id": emp1["id"], "start_date": "2026-12-01"},
    )
    assert c_other.status_code == 201

    # Assign emp2 to shop -> c1 automatically becomes is_valid=0 with end_date=2026-12-02, while other_shop stays valid
    c2 = client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"shop_id": shop["id"], "employee_id": emp2["id"], "start_date": "2026-12-02"},
    )
    assert c2.status_code == 201
    c2_data = c2.get_json()["data"]
    assert c2_data["is_valid"] == 1
    assert c2_data["deactivated_charge_ids"] == [c1_data["id"]]

    charges_for_shop = client.get(
        f"/api/v1/org/shop-charges?shop_id={shop['id']}", headers=auth_headers
    ).get_json()["data"]
    by_id = {row["id"]: row for row in charges_for_shop}
    assert by_id[c1_data["id"]]["is_valid"] == 0
    assert by_id[c1_data["id"]]["end_date"] == "2026-12-02"
    assert by_id[c2_data["id"]]["is_valid"] == 1

    active_for_shop = client.get(
        f"/api/v1/org/shop-charges?shop_id={shop['id']}&is_valid=1", headers=auth_headers
    ).get_json()["data"]
    assert len(active_for_shop) == 1
    assert active_for_shop[0]["employee_id"] == emp2["id"]

    # Other shop's active charge is untouched
    active_other = client.get(
        f"/api/v1/org/shop-charges?shop_id={other_shop['id']}&is_valid=1", headers=auth_headers
    ).get_json()["data"]
    assert len(active_other) == 1
    assert active_other[0]["employee_id"] == emp1["id"]


def test_legal_entity_shop_binding_and_filtering_across_shops_orders_reports(client, auth_headers):
    """Group tenant manages 1 GENERAL + multiple SMALL_SCALE legal entities bound to 1688 shops, with filtering across shops, orders, and reports."""
    ent_gen = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={
            "entity_code": "ENT-GEN-01",
            "entity_name": "星尘生物科技（一般纳税人总公司）",
            "taxpayer_type": "GENERAL",
            "tax_no": "91140000MA0GEN0001",
            "bank_name": "中国工商银行",
            "bank_account": "622202000001",
        },
    )
    assert ent_gen.status_code == 201
    e_gen = ent_gen.get_json()["data"]

    e_s1 = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={
            "entity_code": "ENT-SM-01",
            "entity_name": "星尘贸易一部（小规模）",
            "taxpayer_type": "SMALL_SCALE",
            "tax_no": "91140000MA0SM00001",
        },
    ).get_json()["data"]
    e_s2 = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={
            "entity_code": "ENT-SM-02",
            "entity_name": "星尘贸易二部（小规模）",
            "taxpayer_type": "SMALL_SCALE",
            "tax_no": "91140000MA0SM00002",
        },
    ).get_json()["data"]

    # Duplicate tax_no rejected -> 409
    assert (
        client.post(
            "/api/v1/org/entities",
            headers=auth_headers,
            json={
                "entity_name": "重复税号公司",
                "taxpayer_type": "SMALL_SCALE",
                "tax_no": "91140000MA0SM00001",
            },
        ).status_code
        == 409
    )

    # Bind one 1688 shop to each entity
    sh_gen = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": e_gen["id"], "shop_name": "1688一般纳税人旗舰店", "platform": "1688"},
    ).get_json()["data"]
    sh_s1 = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": e_s1["id"], "shop_name": "1688小规模一店", "platform": "1688"},
    ).get_json()["data"]
    sh_s2 = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": e_s2["id"], "shop_name": "1688小规模二店", "platform": "1688"},
    ).get_json()["data"]
    assert sh_gen["entity_name"] == "星尘生物科技（一般纳税人总公司）"
    assert sh_gen["taxpayer_type"] == "GENERAL"
    assert sh_s1["taxpayer_type"] == "SMALL_SCALE"

    # Filter shops by taxpayer_type & entity_id
    gen_shops = client.get("/api/v1/org/shops?taxpayer_type=GENERAL", headers=auth_headers).get_json()[
        "data"
    ]
    assert [s["id"] for s in gen_shops] == [sh_gen["id"]]
    sm_shops = client.get(
        "/api/v1/org/shops?taxpayer_type=SMALL_SCALE", headers=auth_headers
    ).get_json()["data"]
    assert {s["id"] for s in sm_shops} == {sh_s1["id"], sh_s2["id"]}

    # Bound entity cannot be deleted until unbound
    assert client.delete(f"/api/v1/org/entities/{e_s2['id']}", headers=auth_headers).status_code == 400

    # Create orders across the three shops
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "多主体测试客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "多主体测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "ENT-SKU-01"},
    ).get_json()["data"]

    o_gen = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": sh_gen["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-GEN-01",
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "500.00"}],
        },
    ).get_json()["data"]
    assert o_gen["entity_id"] == e_gen["id"]
    assert o_gen["taxpayer_type"] == "GENERAL"

    o_s1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": sh_s1["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-SM1-01",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "300.00"}],
        },
    ).get_json()["data"]
    o_s2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": sh_s2["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-SM2-01",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "200.00"}],
        },
    ).get_json()["data"]

    # Filter orders by taxpayer_type and entity_id
    gen_orders = client.get(
        "/api/v1/orders?taxpayer_type=GENERAL", headers=auth_headers
    ).get_json()["data"]["items"]
    assert [o["id"] for o in gen_orders] == [o_gen["id"]]

    sm_orders = client.get(
        "/api/v1/orders?taxpayer_type=SMALL_SCALE", headers=auth_headers
    ).get_json()["data"]["items"]
    assert {o["id"] for o in sm_orders} == {o_s1["id"], o_s2["id"]}

    s1_orders = client.get(
        f"/api/v1/orders?entity_id={e_s1['id']}", headers=auth_headers
    ).get_json()["data"]["items"]
    assert [o["id"] for o in s1_orders] == [o_s1["id"]]

    # Dashboard breakdown & filtering by taxpayer_type / entity_id
    dash_all = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert dash_all["gmv"] == "1500.00"
    assert len(dash_all["entity_breakdown"]) == 3

    dash_sm = client.get(
        "/api/v1/reports/dashboard?taxpayer_type=SMALL_SCALE", headers=auth_headers
    ).get_json()["data"]
    assert dash_sm["order_count"] == 2
    assert dash_sm["gmv"] == "500.00"

    dash_gen = client.get(
        f"/api/v1/reports/dashboard?entity_id={e_gen['id']}", headers=auth_headers
    ).get_json()["data"]
    assert dash_gen["order_count"] == 1
    assert dash_gen["gmv"] == "1000.00"

    # SKU velocity & sales performance filter by taxpayer_type
    vel_sm = client.get(
        "/api/v1/reports/sku-velocity?taxpayer_type=SMALL_SCALE", headers=auth_headers
    ).get_json()["data"]
    assert vel_sm[0]["sales_amount"] == "500.00"

    perf_gen = client.get(
        "/api/v1/orders/sales-performance?taxpayer_type=GENERAL", headers=auth_headers
    ).get_json()["data"]
    assert perf_gen[0]["gross_amount"] == "1000.00"


def test_order_channel_online_uses_platform_order_no_and_offline_auto_generates(client, auth_headers):
    """Online orders use platform_order_no as order_no (unique); offline orders on the same shop auto-generate ORD... order_no."""
    shop_1688 = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "1688全渠道店铺", "platform": "1688"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "线上线下测试客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "渠道测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "CH-SKU-01"},
    ).get_json()["data"]

    # 1. Online order without platform_order_no -> 422
    bad_online = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop_1688["id"],
            "order_channel": "ONLINE",
            "customer_id": customer["id"],
            "platform_order_no": "   ",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    )
    assert bad_online.status_code == 422

    # 2. Online order with platform_order_no -> order_no == platform_order_no
    ok_online = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop_1688["id"],
            "order_channel": "ONLINE",
            "customer_id": customer["id"],
            "platform_order_no": "16882026120299887766",
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "100.00"}],
        },
    )
    assert ok_online.status_code == 201
    o_on = ok_online.get_json()["data"]
    assert o_on["order_channel"] == "ONLINE"
    assert o_on["order_no"] == "16882026120299887766"
    assert o_on["platform_order_no"] == "16882026120299887766"

    # 3. Duplicate online order_no -> 409
    dup_online = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop_1688["id"],
            "order_channel": "ONLINE",
            "customer_id": customer["id"],
            "platform_order_no": "16882026120299887766",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    )
    assert dup_online.status_code == 409

    # 4. Offline order on the SAME 1688 shop -> no platform_order_no needed, auto-generates ORD...
    ok_offline = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop_1688["id"],
            "order_channel": "OFFLINE",
            "customer_id": customer["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "150.00"}],
        },
    )
    assert ok_offline.status_code == 201
    o_off = ok_offline.get_json()["data"]
    assert o_off["order_channel"] == "OFFLINE"
    assert o_off["order_no"].startswith("ORD")
    assert o_off["platform_order_no"] == ""

    # 5. Filter by order_channel
    only_on = client.get("/api/v1/orders?order_channel=ONLINE", headers=auth_headers).get_json()[
        "data"
    ]["items"]
    assert [r["id"] for r in only_on] == [o_on["id"]]
    only_off = client.get("/api/v1/orders?order_channel=OFFLINE", headers=auth_headers).get_json()[
        "data"
    ]["items"]
    assert [r["id"] for r in only_off] == [o_off["id"]]


def test_activated_db_designs_and_business_audit_logs(client, auth_headers):
    """Verify order consignee/remark+edit, PO quote_id/shipping_fee/production_date, supplier multi-contacts, and audit logs."""
    # 1. Supplier + multi-contacts CRUD
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-ACT-01", "supplier_name": "激活功能测试原料厂"},
    ).get_json()["data"]
    c1 = client.post(
        f"/api/v1/partners/suppliers/{sup['id']}/contacts",
        headers=auth_headers,
        json={"contact_name": "张销售", "contact_phone": "13800001111", "position": "销售经理", "is_default": 1},
    )
    assert c1.status_code == 201
    c2 = client.post(
        f"/api/v1/partners/suppliers/{sup['id']}/contacts",
        headers=auth_headers,
        json={"contact_name": "李跟单", "contact_phone": "13800002222", "position": "跟单"},
    )
    assert c2.status_code == 201
    contacts = client.get(
        f"/api/v1/partners/suppliers/{sup['id']}/contacts", headers=auth_headers
    ).get_json()["data"]
    assert len(contacts) == 2
    del_c = client.delete(
        f"/api/v1/partners/contacts/{c2.get_json()['data']['id']}", headers=auth_headers
    )
    assert del_c.status_code == 200
    assert len(
        client.get(f"/api/v1/partners/suppliers/{sup['id']}/contacts", headers=auth_headers).get_json()["data"]
    ) == 1

    # 2. Legal entity + shop + shop charge (audit logged)
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "审计测试主体有限公司", "taxpayer_type": "GENERAL"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"shop_name": "审计测试店铺", "platform": "OFFLINE", "entity_id": ent["id"]},
    ).get_json()["data"]
    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "审计专员",
            "gender": "男",
            "id_card": "310101199205061234",
            "phone": "13900009999",
            "address": "上海市浦东新区",
        },
    ).get_json()["data"]
    charge = client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"employee_id": emp["id"], "shop_id": shop["id"]},
    )
    assert charge.status_code == 201

    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WK", "warehouse_name": "审计主仓"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "审计原料A"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "25kg/桶", "sku_code": "ACT-SKU-01"},
    ).get_json()["data"]

    # 3. Supplier quote -> Purchase order with quote_id + shipping_fee + remark -> Receive with production_date
    quote = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "sku_id": sku["id"],
            "quote_price": "188.5000",
            "min_order_qty": "1",
        },
    ).get_json()["data"]
    po_resp = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "warehouse_id": wh["id"],
            "shipping_fee": "65.00",
            "remark": "附出厂质检COA",
            "items": [
                {
                    "sku_id": sku["id"],
                    "quote_id": quote["id"],
                    "quantity": "10",
                    "unit_price": "188.50",
                }
            ],
        },
    )
    assert po_resp.status_code == 201
    po = po_resp.get_json()["data"]
    po_detail = client.get(f"/api/v1/purchases/{po['id']}", headers=auth_headers).get_json()["data"]
    assert float(po_detail["shipping_fee"]) == 65.0
    assert po_detail["remark"] == "附出厂质检COA"
    assert po_detail["items"][0]["quote_id"] == quote["id"]
    assert po_detail["items"][0]["quote_no"] == quote["quote_no"]

    rec_resp = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-PROD-DATE-01",
            "items": [
                {
                    "purchase_item_id": po_detail["items"][0]["id"],
                    "inbound_qty": "10",
                    "goods_name": "审计原料A",
                    "spec": "25kg/桶",
                    "weight": "250",
                    "production_date": "2026-11-01",
                    "expire_date": "2028-11-01",
                }
            ],
        },
    )
    assert rec_resp.status_code == 200
    batch = rec_resp.get_json()["data"]["received_batches"][0]
    assert batch["production_date"] == "2026-11-01"
    assert batch["expire_date"] == "2028-11-01"

    # 4. Order with consignee/address/remark -> update -> ship -> payment
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "审计测试客户"},
    ).get_json()["data"]
    ord_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "consignee": "陈总",
            "consignee_phone": "13700001111",
            "consignee_address": "上海市浦东新区张江高科技园区88号",
            "remark": "工作日白天送货",
            "paid": False,  # 挂账订单，后面单独登记收款
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "300.00"}],
        },
    )
    assert ord_resp.status_code == 201
    order = ord_resp.get_json()["data"]
    assert order["consignee"] == "陈总"
    assert order["consignee_address"] == "上海市浦东新区张江高科技园区88号"
    assert order["remark"] == "工作日白天送货"

    upd_resp = client.put(
        f"/api/v1/orders/{order['id']}",
        headers=auth_headers,
        json={
            "consignee": "陈助理",
            "consignee_address": "上海市浦东新区张江路99号",
            "remark": "改发顺丰加急",
        },
    )
    assert upd_resp.status_code == 200
    updated = upd_resp.get_json()["data"]
    assert updated["consignee"] == "陈助理"
    assert updated["consignee_address"] == "上海市浦东新区张江路99号"
    assert updated["remark"] == "改发顺丰加急"

    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": wh["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "25.00",
        },
    )
    assert ship_resp.status_code == 201

    pay_resp = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "600.00", "pay_method": "BANK"},
    )
    assert pay_resp.status_code == 201

    # 5. Verify audit logs captured across modules
    audit_resp = client.get("/api/v1/auth/audit-logs?page_size=100", headers=auth_headers)
    assert audit_resp.status_code == 200
    audit_items = audit_resp.get_json()["data"]["items"]
    pairs = {(a["module"], a["action"]) for a in audit_items}
    expected_pairs = {
        ("org", "create_legal_entity"),
        ("org", "assign_shop_charge"),
        ("purchase", "create"),
        ("purchase", "receive"),
        ("order", "create"),
        ("order", "update"),
        ("fulfillment", "ship"),
        ("finance", "record_payment"),
    }
    assert expected_pairs.issubset(pairs)
    order_create_logs = [a for a in audit_items if a["module"] == "order" and a["action"] == "create"]
    assert order_create_logs and order_create_logs[0]["operator_id"] is not None


def test_supplier_quotes_multi_sku_batch_and_search(client, auth_headers):
    """Supplier quote batch endpoint creates multiple SKU quotes under one shared prefix with validation."""
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-MQ-01", "supplier_name": "多品报价供应商"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "多规格透明质酸"},
    ).get_json()["data"]
    sku1 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "MQ-1KG"},
    ).get_json()["data"]
    sku2 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "5kg/桶", "sku_code": "MQ-5KG"},
    ).get_json()["data"]
    sku3 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "25kg/桶", "sku_code": "MQ-25KG"},
    ).get_json()["data"]

    # 1. Duplicate SKU in same batch -> 422
    dup_resp = client.post(
        "/api/v1/partners/supplier-quotes/batch",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "items": [
                {"sku_id": sku1["id"], "quote_price": "100.00"},
                {"sku_id": sku1["id"], "quote_price": "95.00"},
            ],
        },
    )
    assert dup_resp.status_code == 422

    # 2. Valid multi-SKU batch (3 SKUs) -> 201
    ok_resp = client.post(
        "/api/v1/partners/supplier-quotes/batch",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "is_tax_included": 1,
            "remark": "2026Q4报价单",
            "items": [
                {"sku_id": sku1["id"], "quote_price": "320.00", "min_order_qty": "1", "remark": "小包装"},
                {"sku_id": sku2["id"], "quote_price": "300.00", "min_order_qty": "5"},
                {"sku_id": sku3["id"], "quote_price": "280.00", "min_order_qty": "25", "is_tax_included": 0},
            ],
        },
    )
    assert ok_resp.status_code == 201
    body = ok_resp.get_json()["data"]
    base_no = body["batch_quote_no"]
    assert body["count"] == 3
    assert [it["quote_no"] for it in body["items"]] == [
        f"{base_no}-01",
        f"{base_no}-02",
        f"{base_no}-03",
    ]
    assert body["items"][0]["remark"] == "2026Q4报价单；小包装"
    assert body["items"][1]["is_tax_included"] == 1
    assert body["items"][2]["is_tax_included"] == 0

    # 3. Search by shared batch quote_no keyword returns all 3 rows
    search_resp = client.get(
        f"/api/v1/partners/supplier-quotes?keyword={base_no}&active_only=true",
        headers=auth_headers,
    )
    assert search_resp.status_code == 200
    assert search_resp.get_json()["data"]["pagination"]["total"] == 3

    # 4. Update single quote price and verify live SKU cost catalog reflects it
    upd = client.put(
        f"/api/v1/partners/supplier-quotes/{body['items'][0]['id']}",
        headers=auth_headers,
        json={"quote_price": "315.00"},
    )
    assert upd.status_code == 200
    catalog = client.get("/api/v1/products/skus/cost-catalog", headers=auth_headers).get_json()["data"]
    sku1_cost = next(c for c in catalog if c["sku_id"] == sku1["id"])
    assert float(sku1_cost["cost_price"]) == 315.0
    assert sku1_cost["cost_source"] == "QUOTE"


def test_rbac_preset_roles_live_revocation_scope_and_sensitive_read_protection(client, auth_headers):
    """Verify builtin perms, 5 preset roles, role data_scope merge, sensitive read guards, PII masking, anti-escalation, and live token revocation."""
    # 1. Builtin permissions & 5 preset roles auto-seeded on bootstrap
    perms = client.get("/api/v1/auth/permissions", headers=auth_headers).get_json()["data"]
    perm_codes = {p["perm_code"] for p in perms}
    assert {"order:write", "purchase:read", "finance:read", "report:read", "org:read", "auth:manage"}.issubset(perm_codes)

    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    role_by_code = {r["role_code"]: r for r in roles}
    assert {"sales", "shop_manager", "purchaser", "warehouse", "finance"}.issubset(role_by_code.keys())

    # 2. Cannot disable the last super-admin
    me_admin = client.get("/api/v1/auth/me", headers=auth_headers).get_json()["data"]
    disable_last = client.patch(
        f"/api/v1/auth/users/{me_admin['user_id']}",
        headers=auth_headers,
        json={"status": 0},
    )
    assert disable_last.status_code == 400

    # 3. Create 2 employees + 1 sales rep (SELF) and 1 shop manager (user.data_scope=SELF but role=SHOP -> effective SHOP)
    emp_sales = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "小李销售",
            "gender": "男",
            "id_card": "310101199501011234",
            "phone": "13800138001",
            "address": "上海市静安区隐私地址1号",
        },
    ).get_json()["data"]
    emp_other = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "小王同事",
            "gender": "女",
            "id_card": "310101199602022345",
            "phone": "13900139002",
            "address": "上海市徐汇区隐私地址2号",
        },
    ).get_json()["data"]

    sales_user = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_li",
            "password": "InitPassword1",
            "employee_id": emp_sales["id"],
            "data_scope": "SELF",
            "role_ids": [role_by_code["sales"]["id"]],
        },
    ).get_json()["data"]
    mgr_user = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "mgr_wang",
            "password": "InitPassword1",
            "employee_id": emp_other["id"],
            "data_scope": "SELF",
            "role_ids": [role_by_code["shop_manager"]["id"]],
        },
    ).get_json()["data"]

    # Determine company_code from login or bootstrap fixture (conftest uses TEST01)
    sales_login = client.post(
        "/api/v1/auth/login",
        json={ "username": "sales_li", "password": "InitPassword1"},
    )
    assert sales_login.status_code == 200
    sales_token = sales_login.get_json()["data"]["access_token"]
    sales_headers = {"Authorization": f"Bearer {sales_token}"}

    mgr_login = client.post(
        "/api/v1/auth/login",
        json={ "username": "mgr_wang", "password": "InitPassword1"},
    )
    assert mgr_login.status_code == 200
    mgr_headers = {"Authorization": f"Bearer {mgr_login.get_json()['data']['access_token']}"}

    # Verify role.data_scope merge: mgr has user.data_scope=SELF + role.data_scope=SHOP -> effective SHOP
    mgr_me = client.get("/api/v1/auth/me", headers=mgr_headers).get_json()["data"]
    assert mgr_me["data_scope"] == "SHOP"

    # 4. Sensitive read endpoints blocked with 403 for sales rep
    for protected_url in (
        "/api/v1/purchases",
        "/api/v1/orders/payments",
        "/api/v1/orders/refunds",
        "/api/v1/partners/supplier-quotes",
        "/api/v1/reports/sales-performance/export",
        "/api/v1/auth/users",
    ):
        resp = client.get(protected_url, headers=sales_headers)
        assert resp.status_code == 403, f"Expected 403 on {protected_url}, got {resp.status_code}"

    # 5. Employee PII masking: sales rep cannot see colleague's id_card/address/raw phone, but sees own
    emp_list = client.get("/api/v1/org/employees", headers=sales_headers).get_json()["data"]
    emp_by_id = {e["id"]: e for e in emp_list}
    assert emp_by_id[emp_other["id"]]["id_card"] == ""
    assert emp_by_id[emp_other["id"]]["address"] == ""
    assert emp_by_id[emp_other["id"]]["phone"] == "139****9002"
    assert emp_by_id[emp_sales["id"]]["id_card"] == "310101199501011234"

    # 6. Row-level data scope on dashboard & orders (sales rep only sees own order, not admin's)
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "隔离测试店铺", "platform": "OFFLINE"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "隔离测试客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "隔离测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "RBAC-SKU-01"},
    ).get_json()["data"]

    # Admin order (1000) vs Sales rep order (250)
    # 客户私有归属校验：销售不能给管理员私有客户下单，需要自己建档客户
    sales_cust = client.post(
        "/api/v1/partners/customers",
        headers=sales_headers,
        json={"customer_type": 2, "customer_name": "销售自建客户-隔离测试"},
    ).get_json()["data"]
    client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "employee_id": emp_other["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "1000.00"}],
        },
    )
    client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": sales_cust["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "250.00"}],
        },
    )
    sales_dash = client.get("/api/v1/reports/dashboard", headers=sales_headers).get_json()["data"]
    assert float(sales_dash["gmv"]) == 250.0
    admin_dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert float(admin_dash["gmv"]) == 1250.0

    # 7. Self change-password revokes old token immediately, new token works
    chg = client.post(
        "/api/v1/auth/change-password",
        headers=sales_headers,
        json={"old_password": "InitPassword1", "new_password": "NewPassword2"},
    )
    assert chg.status_code == 200
    new_sales_token = chg.get_json()["data"]["access_token"]
    assert client.get("/api/v1/auth/me", headers=sales_headers).status_code == 401
    new_sales_headers = {"Authorization": f"Bearer {new_sales_token}"}
    assert client.get("/api/v1/auth/me", headers=new_sales_headers).status_code == 200

    # 8. Employee resignation immediately revokes active JWT & blocks login
    resign = client.patch(
        f"/api/v1/org/employees/{emp_sales['id']}/status",
        headers=auth_headers,
        json={"status": 0},
    )
    assert resign.status_code == 200
    assert client.get("/api/v1/auth/me", headers=new_sales_headers).status_code == 401
    relogin = client.post(
        "/api/v1/auth/login",
        json={ "username": "sales_li", "password": "NewPassword2"},
    )
    assert relogin.status_code == 401

    # 9. Non-super-admin with auth:manage cannot escalate to super_admin
    perm_auth_manage = next(p for p in perms if p["perm_code"] == "auth:manage")
    sub_admin_role = client.post(
        "/api/v1/auth/roles",
        headers=auth_headers,
        json={"role_code": "sub_admin", "role_name": "子管理员", "data_scope": "COMPANY"},
    ).get_json()["data"]
    client.post(
        f"/api/v1/auth/roles/{sub_admin_role['id']}/permissions",
        headers=auth_headers,
        json={"ids": [perm_auth_manage["id"]]},
    )
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sub_adm",
            "password": "SubPassword1",
            "data_scope": "COMPANY",
            "role_ids": [sub_admin_role["id"]],
        },
    )
    sub_users = client.get("/api/v1/auth/users", headers=auth_headers).get_json()["data"]
    sub_adm_id = next(u["id"] for u in sub_users if u["username"] == "sub_adm")
    sub_token = client.post(
        "/api/v1/auth/login",
        json={ "username": "sub_adm", "password": "SubPassword1"},
    ).get_json()["data"]["access_token"]
    sub_headers = {"Authorization": f"Bearer {sub_token}"}
    escalate = client.post(
        "/api/v1/auth/users",
        headers=sub_headers,
        json={"username": "evil_super", "password": "EvilPassword1", "is_super_admin": 1},
    )
    assert escalate.status_code == 403
    # Even a non-super account holding auth:manage cannot create accounts or assign roles.
    create_normal = client.post(
        "/api/v1/auth/users",
        headers=sub_headers,
        json={"username": "evil_normal", "password": "EvilPassword1"},
    )
    assert create_normal.status_code == 403
    assign_roles = client.post(
        f"/api/v1/auth/users/{sub_adm_id}/roles",
        headers=sub_headers,
        json={"ids": [sub_admin_role["id"]]},
    )
    assert assign_roles.status_code == 403


def test_sample_order_per_sku_sample_fee_and_non_negative_validation(client, auth_headers):
    """Each SKU in a sample order can carry its own sample_fee (>= 0) and auto-sums onto the order."""
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "打样收费测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "打样收费客户"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "黄芪提取物"},
    ).get_json()["data"]
    sku1 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "100g/袋", "sku_code": "SMP-FEE-01"},
    ).get_json()["data"]
    sku2 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "500g/袋", "sku_code": "SMP-FEE-02"},
    ).get_json()["data"]
    sku3 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "SMP-FEE-03"},
    ).get_json()["data"]

    # 1. Negative item sample_fee -> 422
    neg_item = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [{"sku_id": sku1["id"], "quantity": "0.1", "sample_fee": "-10.00"}],
        },
    )
    assert neg_item.status_code == 422
    assert "0" in neg_item.get_json()["message"]

    # 2. Negative header sample_fee -> 422
    neg_header = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "sample_fee": "-5.00",
            "items": [{"sku_id": sku1["id"], "quantity": "0.1", "sample_fee": "0"}],
        },
    )
    assert neg_header.status_code == 422

    # 3. Valid multi-SKU sample order with individual fees (50.00 + 0.00 + 35.50 = 85.50)
    resp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [
                {"sku_id": sku1["id"], "quantity": "0.1", "sample_fee": "50.00"},
                {"sku_id": sku2["id"], "quantity": "0.2", "sample_fee": "0.00"},
                {"sku_id": sku3["id"], "quantity": "0.5", "sample_fee": "35.50"},
            ],
        },
    )
    assert resp.status_code == 201
    created = resp.get_json()["data"]
    assert float(created["sample_fee"]) == 85.5
    fee_by_sku = {it["sku_id"]: float(it["sample_fee"]) for it in created["items"]}
    assert fee_by_sku == {sku1["id"]: 50.0, sku2["id"]: 0.0, sku3["id"]: 35.5}

    # 4. Detail endpoint also returns per-SKU sample_fee and summed total
    detail = client.get(
        f"/api/v1/fulfillment/samples/{created['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    assert float(detail["sample_fee"]) == 85.5
    assert {it["sku_id"]: float(it["sample_fee"]) for it in detail["items"]} == {
        sku1["id"]: 50.0,
        sku2["id"]: 0.0,
        sku3["id"]: 35.5,
    }


def test_security_refresh_revocation_fulfillment_idor_and_finance_guards(client, auth_headers):
    """Verify refresh-token revocation, contact cross-type perm, fulfillment detail IDOR, and finance caps."""
    # Setup basic master data
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "风控测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-SEC-01", "warehouse_name": "风控测试仓"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "风控测试客户"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-SEC-01", "supplier_name": "风控测试供应商"},
    ).get_json()["data"]
    sup_contact = client.post(
        f"/api/v1/partners/suppliers/{sup['id']}/contacts",
        headers=auth_headers,
        json={"contact_name": "供应商李总", "phone": "13800001111"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "风控原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "SEC-SKU-01"},
    ).get_json()["data"]
    inb = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "supplier_id": sup["id"],
            "sku_id": sku["id"],
            "qty": "50",
            "purchase_price": "100.00",
        },
    )
    assert inb.status_code == 201

    # Create a sales user (SELF data scope, has customer:write but NOT supplier:write)
    emp_rep = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "业务员小陈",
            "gender": "男",
            "phone": "13700001234",
            "id_card": "140101199501011234",
            "address": "山西省太原市",
        },
    ).get_json()["data"]
    emp_other = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "业务员小王",
            "gender": "女",
            "phone": "13700005678",
            "id_card": "140101199602025678",
            "address": "山西省太原市",
        },
    ).get_json()["data"]
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sec_rep",
            "password": "InitPassword1",
            "employee_id": emp_rep["id"],
            "data_scope": "SELF",
            "role_ids": [sales_role["id"]],
        },
    )
    login_data = client.post(
        "/api/v1/auth/login",
        json={ "username": "sec_rep", "password": "InitPassword1"},
    ).get_json()["data"]
    rep_headers = {"Authorization": f"Bearer {login_data['access_token']}"}
    old_refresh_headers = {"Authorization": f"Bearer {login_data['refresh_token']}"}

    # 1. Sales rep with customer:write CANNOT modify/delete a supplier contact -> 403
    assert (
        client.put(
            f"/api/v1/partners/contacts/{sup_contact['id']}",
            headers=rep_headers,
            json={"contact_name": "被越权修改"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/partners/contacts/{sup_contact['id']}",
            headers=rep_headers,
        ).status_code
        == 403
    )

    # 2. Fulfillment detail IDOR protection: other rep's delivery/return/sample -> 403
    other_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "employee_id": emp_other["id"],
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    other_delivery = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": other_order["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "15.00",
        },
    ).get_json()["data"]
    other_return = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": other_order["id"],
            "warehouse_id": wh["id"],
            "items": [{"order_item_id": other_order["items"][0]["id"], "return_qty": "1", "quality_status": 1}],
        },
    ).get_json()["data"]
    other_sample = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "employee_id": emp_other["id"],
            "items": [{"sku_id": sku["id"], "quantity": "0.1", "sample_fee": "20.00"}],
        },
    ).get_json()["data"]

    assert client.get(f"/api/v1/fulfillment/deliveries/{other_delivery['id']}", headers=rep_headers).status_code == 403
    assert client.get(f"/api/v1/fulfillment/returns/{other_return['id']}", headers=rep_headers).status_code == 403
    assert client.get(f"/api/v1/fulfillment/samples/{other_sample['id']}", headers=rep_headers).status_code == 403

    # 3. Finance payment & refund guards
    # Overpayment on 400.00 order -> 400
    overpay = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": other_order["id"], "pay_amount": "500.00", "pay_method": "BANK"},
    )
    assert overpay.status_code == 400

    # Payment on cancelled order -> 400
    cancelled_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "paid": False,
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    cancel_resp = client.patch(f"/api/v1/orders/{cancelled_order['id']}/cancel", headers=auth_headers)
    assert cancel_resp.status_code == 200
    pay_cancelled = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": cancelled_order["id"], "pay_amount": "100.00", "pay_method": "BANK"},
    )
    assert pay_cancelled.status_code == 400

    # Over-refund beyond 400.00 -> 400
    over_refund = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": other_order["id"], "refund_amount": "450.00", "refund_method": "BANK"},
    )
    assert over_refund.status_code == 400

    # Mismatched return_id on another order -> 400
    mismatched_return = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": cancelled_order["id"],
            "return_id": other_return["id"],
            "refund_amount": "50.00",
            "refund_method": "BANK",
        },
    )
    assert mismatched_return.status_code == 400

    # 4. Refresh token revocation after password change AND after resignation
    chg = client.post(
        "/api/v1/auth/change-password",
        headers=rep_headers,
        json={"old_password": "InitPassword1", "new_password": "NewPassword2"},
    )
    assert chg.status_code == 200
    new_refresh_headers = {"Authorization": f"Bearer {chg.get_json()['data']['refresh_token']}"}
    # Old refresh token MUST fail with 401
    assert client.post("/api/v1/auth/refresh", headers=old_refresh_headers).status_code == 401
    # New refresh token works while active
    assert client.post("/api/v1/auth/refresh", headers=new_refresh_headers).status_code == 200
    # After resignation, new refresh token MUST also fail with 401
    assert (
        client.patch(
            f"/api/v1/org/employees/{emp_rep['id']}/status",
            headers=auth_headers,
            json={"status": 0},
        ).status_code
        == 200
    )
    assert client.post("/api/v1/auth/refresh", headers=new_refresh_headers).status_code == 401


def test_hardening_lockout_state_machines_doc_seq_statement_scope_and_excel(client, auth_headers):
    """Verify items 3-10: password strength, login lockout, state machines, assign_sales, statement scope, doc seq, Excel sanitization."""
    from io import BytesIO
    from openpyxl import load_workbook
    from app.utils.excel_util import export_rows_to_excel_bytes

    # 1. Password strength policy (>= 8 chars with letter + digit)
    for weak in ("short1", "onlyletters", "12345678"):
        resp = client.post(
            "/api/v1/auth/users",
            headers=auth_headers,
            json={"username": f"weak_{weak}", "password": weak, "data_scope": "SELF"},
        )
        assert resp.status_code == 422

    # 2. Unified login error message + 5-failure temporary lockout
    bad_company = client.post(
        "/api/v1/auth/login",
        json={ "username": "admin", "password": "WrongPassword1"},
    )
    assert bad_company.status_code == 401
    bad_company_msg = bad_company.get_json()["message"]

    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={"username": "lock_test_user", "password": "GoodPassword1", "data_scope": "SELF"},
    )
    for attempt in range(4):
        r = client.post(
            "/api/v1/auth/login",
            json={ "username": "lock_test_user", "password": "WrongPassword1"},
        )
        assert r.status_code == 401
        assert r.get_json()["message"] == bad_company_msg

    r5 = client.post(
        "/api/v1/auth/login",
        json={ "username": "lock_test_user", "password": "WrongPassword1"},
    )
    assert r5.status_code == 401
    assert "锁定" in r5.get_json()["message"]

    # Even with the right password, account stays locked during the lockout window
    r_locked = client.post(
        "/api/v1/auth/login",
        json={ "username": "lock_test_user", "password": "GoodPassword1"},
    )
    assert r_locked.status_code == 401
    assert "锁定" in r_locked.get_json()["message"]

    # Setup master data
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "加固测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-HD-01", "warehouse_name": "加固仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-HD-01", "supplier_name": "加固供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "=HYPERLINK(\"http://evil\",\"客户\")"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "加固原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "HD-SKU-01"},
    ).get_json()["data"]
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "supplier_id": sup["id"],
            "sku_id": sku["id"],
            "qty": "20",
            "purchase_price": "50.00",
        },
    )

    # 3. Sequential daily document numbers (ORD...0001 -> ORD...0002)
    ord1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    ord2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "150.00"}],
        },
    ).get_json()["data"]
    assert ord1["order_no"].endswith("0001")
    assert ord2["order_no"].endswith("0002")

    # 4. Cannot finish unshipped order -> 400
    assert client.patch(f"/api/v1/orders/{ord1['id']}/finish", headers=auth_headers).status_code == 400

    # 5. assign_sales rejects nonexistent or resigned employee
    assert (
        client.patch(
            f"/api/v1/orders/{ord1['id']}/assign-sales",
            headers=auth_headers,
            json={"employee_id": 999999, "reason": "测试不存在"},
        ).status_code
        == 404
    )
    emp_resigned = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "离职测试员",
            "gender": "男",
            "phone": "13500001111",
            "id_card": "140101199001011234",
            "address": "山西太原",
        },
    ).get_json()["data"]
    client.patch(
        f"/api/v1/org/employees/{emp_resigned['id']}/status",
        headers=auth_headers,
        json={"status": 0},
    )
    assert (
        client.patch(
            f"/api/v1/orders/{ord1['id']}/assign-sales",
            headers=auth_headers,
            json={"employee_id": emp_resigned["id"], "reason": "测试离职"},
        ).status_code
        == 400
    )

    # 6. Return & sample state machine rules
    client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": ord1["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "10.00",
        },
    )
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": ord1["id"],
            "warehouse_id": wh["id"],
            "items": [{"order_item_id": ord1["items"][0]["id"], "return_qty": "1", "quality_status": 1}],
        },
    ).get_json()["data"]
    # Manual jump to REFUNDED without a refund record -> 400
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret['id']}/status",
            headers=auth_headers,
            json={"status": "REFUNDED"},
        ).status_code
        == 400
    )
    # Sample cannot revert from FINISHED back to INIT -> 400
    smp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku["id"], "quantity": "0.1", "sample_fee": "10.00"}],
        },
    ).get_json()["data"]
    assert (
        client.patch(
            f"/api/v1/fulfillment/samples/{smp['id']}/status",
            headers=auth_headers,
            json={"status": "SHIPPED"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/fulfillment/samples/{smp['id']}/status",
            headers=auth_headers,
            json={"status": "FINISHED"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/fulfillment/samples/{smp['id']}/status",
            headers=auth_headers,
            json={"status": "INIT"},
        ).status_code
        == 400
    )

    # 7. Customer statement export respects SELF data_scope + Excel formula sanitization
    emp_self = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "仅本人业务员",
            "gender": "女",
            "phone": "13500002222",
            "id_card": "140101199102022345",
            "address": "山西太原",
        },
    ).get_json()["data"]
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "stmt_self",
            "password": "GoodPassword1",
            "employee_id": emp_self["id"],
            "data_scope": "SELF",
            "role_ids": [sales_role["id"]],
        },
    )
    self_token = client.post(
        "/api/v1/auth/login",
        json={ "username": "stmt_self", "password": "GoodPassword1"},
    ).get_json()["data"]["access_token"]
    self_headers = {"Authorization": f"Bearer {self_token}"}
    # 他人私有客户：SELF 销售导出对账单必须 403（IDOR 防护）
    denied_stmt = client.get(
        f"/api/v1/reports/customers/{cust['id']}/statement/export",
        headers=self_headers,
    )
    assert denied_stmt.status_code == 403
    # 本人客户：允许导出，SELF 范围下 0 订单仅保留表头 + 合计行
    own_cust = client.post(
        "/api/v1/partners/customers",
        headers=self_headers,
        json={"customer_type": 2, "customer_name": "业务员自建对账客户"},
    ).get_json()["data"]
    stmt_resp = client.get(
        f"/api/v1/reports/customers/{own_cust['id']}/statement/export",
        headers=self_headers,
    )
    assert stmt_resp.status_code == 200
    wb_self = load_workbook(BytesIO(stmt_resp.data))
    # Header row + 合计 row (0 orders owned by emp_self)
    assert wb_self.active.max_row == 2
    assert wb_self.active.cell(row=2, column=1).value == "合计"

    # Admin sees the 2 orders + 合计 row AND customer_name starting with '=' is sanitized with leading apostrophe
    admin_stmt = client.get(
        f"/api/v1/reports/customers/{cust['id']}/statement/export",
        headers=auth_headers,
    )
    assert admin_stmt.status_code == 200
    wb_admin = load_workbook(BytesIO(admin_stmt.data))
    assert wb_admin.active.max_row == 4
    assert str(wb_admin.active["A2"].value).startswith("'")

    # Direct helper check for formula prefixes
    raw_xlsx = export_rows_to_excel_bytes(["名称"], [["=1+1"], ["+cmd"], ["@SUM(A1)"], ["正常文本"]])
    wb_chk = load_workbook(BytesIO(raw_xlsx))
    vals = [wb_chk.active[f"A{i}"].value for i in (2, 3, 4, 5)]
    assert vals == ["'=1+1", "'+cmd", "'@SUM(A1)", "正常文本"]


def test_manual_batch_inbound_supports_multiple_skus_and_suppliers(client, auth_headers):
    """POST /api/v1/inventory/inbound/batch supports multiple SKUs and multiple suppliers under one shared inbound_no."""
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-BLK-01", "warehouse_name": "批量入库仓"},
    ).get_json()["data"]
    sup1 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-BLK-1", "supplier_name": "供应商甲"},
    ).get_json()["data"]
    sup2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-BLK-2", "supplier_name": "供应商乙"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "多品入库原料"},
    ).get_json()["data"]
    sku1 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "BLK-SKU-01"},
    ).get_json()["data"]
    sku2 = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "5kg/袋", "sku_code": "BLK-SKU-02"},
    ).get_json()["data"]

    resp = client.post(
        "/api/v1/inventory/inbound/batch",
        headers=auth_headers,
        json={
            "inbound_type": "CG",
            "warehouse_id": wh["id"],
            "remark": "多供应商联合到货",
            "items": [
                {
                    "sku_id": sku1["id"],
                    "supplier_id": sup1["id"],
                    "qty": "12",
                    "purchase_price": "80.00",
                },
                {
                    "sku_id": sku1["id"],
                    "supplier_id": sup2["id"],
                    "batch_no": "SUP2-LOT-01",
                    "qty": "8",
                    "purchase_price": "85.00",
                },
                {
                    "sku_id": sku2["id"],
                    "supplier_id": sup2["id"],
                    "qty": "5",
                    "purchase_price": "360.00",
                },
            ],
        },
    )
    assert resp.status_code == 201
    data = resp.get_json()["data"]
    assert data["count"] == 3
    inbound_no = data["inbound_no"]
    assert inbound_no.startswith("CG") and "WH-BLK-01" in inbound_no
    batches = data["batches"]
    # All 3 batches share the same inbound_no, have distinct LOT/custom batch_no, and preserve per-line suppliers
    assert all(b["inbound_no"] == inbound_no for b in batches)
    assert len({b["batch_no"] for b in batches}) == 3
    assert batches[0]["supplier_id"] == sup1["id"]
    assert batches[1]["supplier_id"] == sup2["id"]
    assert batches[1]["batch_no"] == "SUP2-LOT-01"
    assert batches[2]["sku_id"] == sku2["id"]
    assert batches[2]["supplier_id"] == sup2["id"]


def test_monthly_settlement_credit_guard_and_fifo_statement_settle(client, app, auth_headers):
    """End-to-end test for natural-month credit billing, sales rep hard-block on over-limit/overdue, and FIFO settle."""
    from datetime import date, timedelta

def _ensure_entity_id(client, auth_headers, name: str = "默认测试主体") -> int:
    rows = client.get("/api/v1/org/entities", headers=auth_headers).get_json()["data"]
    if rows:
        return int(rows[0]["id"])
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": name},
    ).get_json()["data"]
    return int(ent["id"])
    from app.extensions import db
    from app.models.order import OrderInfo
    from app.utils.codegen import today_cn
    from app.utils.date_util import calc_monthly_due_date

    # 0. Unit check on next-month due day clamping (e.g. Jan -> Feb 28 for due_day=31)
    assert calc_monthly_due_date(date(2026, 1, 18), 31) == date(2026, 2, 28)
    assert calc_monthly_due_date(date(2026, 12, 3), 15) == date(2027, 1, 15)

    # 1. Setup shop, SKU, monthly customer (due next month 15th, credit limit 1000.00), and ordinary sales rep
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "月结测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "月结原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "MTH-SKU-01"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "山西月结大客户",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "1000.00",
        },
    ).get_json()["data"]
    assert cust["settlement_type"] == "MONTHLY"
    assert cust["monthly_due_day"] == 15

    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "月结业务员",
            "gender": "男",
            "phone": "13600009999",
            "id_card": "140101199303031234",
            "address": "山西太原",
        },
    ).get_json()["data"]
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "mth_sales",
            "password": "GoodPassword1",
            "employee_id": emp["id"],
            "data_scope": "SELF",
            "role_ids": [sales_role["id"]],
        },
    )
    sales_token = client.post(
        "/api/v1/auth/login",
        json={ "username": "mth_sales", "password": "GoodPassword1"},
    ).get_json()["data"]["access_token"]
    sales_headers = {"Authorization": f"Bearer {sales_token}"}

    # 2. Sales rep places monthly order #1 (600.00 <= 1000.00) -> 201
    o1_resp = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": sku["id"], "quantity": "6", "unit_price": "100.00"}],
        },
    )
    assert o1_resp.status_code == 201
    o1 = o1_resp.get_json()["data"]
    assert o1["settlement_type"] == "MONTHLY"
    assert o1["pay_status"] == 0
    assert o1["due_date"] == calc_monthly_due_date(today_cn(), 15).isoformat()

    # 3. Sales rep tries monthly order #2 (500.00 -> total 1100.00 > 1000.00) -> 400 BLOCKED
    o2_blocked = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": sku["id"], "quantity": "5", "unit_price": "100.00"}],
        },
    )
    assert o2_blocked.status_code == 400
    assert "授信额度" in o2_blocked.get_json()["message"]

    # 4. Admin / Finance overrides and places monthly order #2 (500.00) -> 201 ALLOWED
    o2_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": sku["id"], "quantity": "5", "unit_price": "100.00"}],
        },
    )
    assert o2_resp.status_code == 201
    o2 = o2_resp.get_json()["data"]

    # 5. Simulate overdue on o1 and raise credit_limit -> sales rep STILL blocked due to overdue!
    client.put(
        f"/api/v1/partners/customers/{cust['id']}",
        headers=auth_headers,
        json={"credit_limit": "50000.00"},
    )
    with app.app_context():
        ord1_row = db.session.get(OrderInfo, o1["id"])
        assert ord1_row is not None
        ord1_row.due_date = today_cn() - timedelta(days=3)
        db.session.commit()

    o3_overdue_blocked = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": sku["id"], "quantity": "1", "unit_price": "50.00"}],
        },
    )
    assert o3_overdue_blocked.status_code == 400
    assert "逾期" in o3_overdue_blocked.get_json()["message"]

    # 6. Generate natural-month statement for current month -> sums o1 (600) + o2 (500) = 1100
    period = today_cn().strftime("%Y-%m")
    gen_resp = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": period, "customer_id": cust["id"]},
    )
    assert gen_resp.status_code == 201
    st = gen_resp.get_json()["data"]["statements"][0]
    assert st["order_count"] == 2
    assert float(st["receivable_amount"]) == 1100.0
    assert float(st["unpaid_amount"]) == 1100.0

    # Confirm statement
    assert client.patch(f"/api/v1/orders/statements/{st['id']}/confirm", headers=auth_headers).status_code == 200

    # 7. FIFO lump-sum partial payment: pay 700.00 -> fully pays o1 (600) + partially pays o2 (100)
    settle1 = client.post(
        f"/api/v1/orders/statements/{st['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "700.00", "pay_method": "bank_transfer", "third_party_no": "BANK-001"},
    )
    assert settle1.status_code == 200
    s1_data = settle1.get_json()["data"]
    assert s1_data["status"] == "PARTIAL"
    assert float(s1_data["unpaid_amount"]) == 400.0
    assert len(s1_data["allocations"]) == 2
    assert s1_data["allocations"][0]["order_id"] == o1["id"]
    assert s1_data["allocations"][0]["fully_paid"] is True
    assert s1_data["allocations"][1]["order_id"] == o2["id"]
    assert s1_data["allocations"][1]["fully_paid"] is False

    # 8. Pay remaining 400.00 -> statement SETTLED, both orders pay_status == 1
    settle2 = client.post(
        f"/api/v1/orders/statements/{st['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "400.00", "pay_method": "bank_transfer", "third_party_no": "BANK-002"},
    )
    assert settle2.status_code == 200
    assert settle2.get_json()["data"]["status"] == "SETTLED"
    assert float(settle2.get_json()["data"]["unpaid_amount"]) == 0.0

    # 9. Export Excel statement -> 200
    exp = client.get(f"/api/v1/orders/statements/{st['id']}/export", headers=auth_headers)
    assert exp.status_code == 200
    assert len(exp.data) > 500



def test_update_shop_entity_binding_and_unbinding(client, auth_headers):
    ent1 = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "主体甲生物科技有限公司", "taxpayer_type": "GENERAL"},
    ).get_json()["data"]
    ent2 = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "主体乙生物科技有限公司", "taxpayer_type": "SMALL_SCALE"},
    ).get_json()["data"]

    # Create shop without entity_id / empty string / 0 -> rejected (422)
    for bad_eid in ("", None, 0):
        bad_resp = client.post(
            "/api/v1/org/shops",
            headers=auth_headers,
            json={"entity_id": bad_eid, "shop_name": "测试换主体店铺", "platform": "1688", "shop_url": ""},
        )
        assert bad_resp.status_code == 422
    missing_resp = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"shop_name": "测试换主体店铺", "platform": "1688", "shop_url": ""},
    )
    assert missing_resp.status_code == 422

    # Disabled legal entity cannot bind new shop -> 400
    ent_disabled = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "已停用主体有限公司", "taxpayer_type": "SMALL_SCALE", "status": 0},
    ).get_json()["data"]
    dis_resp = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent_disabled["id"], "shop_name": "停用主体测试店", "platform": "1688"},
    )
    assert dis_resp.status_code == 400

    # Create shop with valid ent1 -> 201
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent1["id"], "shop_name": "测试换主体店铺", "platform": "1688", "shop_url": ""},
    )
    assert shop.status_code == 201
    s = shop.get_json()["data"]
    assert s["entity_id"] == ent1["id"]

    # Bind to ent1
    r1 = client.put(
        f"/api/v1/org/shops/{s['id']}",
        headers=auth_headers,
        json={"entity_id": ent1["id"], "shop_name": "测试换主体店铺", "platform": "1688", "shop_url": ""},
    )
    assert r1.status_code == 200
    assert r1.get_json()["data"]["entity_id"] == ent1["id"]
    assert r1.get_json()["data"]["entity_name"] == "主体甲生物科技有限公司"

    # Switch to ent2
    r2 = client.put(
        f"/api/v1/org/shops/{s['id']}",
        headers=auth_headers,
        json={"entity_id": ent2["id"]},
    )
    assert r2.status_code == 200
    assert r2.get_json()["data"]["entity_id"] == ent2["id"]
    assert r2.get_json()["data"]["taxpayer_type"] == "SMALL_SCALE"

    # Omitting entity_id keeps ent2 intact
    r3 = client.put(
        f"/api/v1/org/shops/{s['id']}",
        headers=auth_headers,
        json={"shop_name": "测试换主体店铺-改名"},
    )
    assert r3.status_code == 200
    assert r3.get_json()["data"]["entity_id"] == ent2["id"]

    # Unbinding entity_id via empty string, null, or 0 is rejected (every shop must bind an active legal entity)
    for clear_val in ("", None, 0):
        client.put(f"/api/v1/org/shops/{s['id']}", headers=auth_headers, json={"entity_id": ent1["id"]})
        ru = client.put(
            f"/api/v1/org/shops/{s['id']}",
            headers=auth_headers,
            json={"entity_id": clear_val, "shop_name": "测试换主体店铺-改名", "platform": "1688", "shop_url": ""},
        )
        assert ru.status_code == 400
    # Switching to a disabled legal entity is also rejected
    r_dis = client.put(
        f"/api/v1/org/shops/{s['id']}",
        headers=auth_headers,
        json={"entity_id": ent_disabled["id"]},
    )
    assert r_dis.status_code == 400


def test_customer_shop_isolation_public_pool_and_interested_products(client, auth_headers):
    # 1. Setup 2 shops
    eid = _ensure_entity_id(client, auth_headers)
    shop_a = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "星尘A店", "platform": "1688"},
    ).get_json()["data"]
    shop_b = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "星尘B店", "platform": "1688"},
    ).get_json()["data"]

    # 2. Fetch preset roles (sales & sales_manager)
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    mgr_role = next(r for r in roles if r["role_code"] == "sales_manager")

    def _create_user(name: str, username: str, id_card: str, phone: str, role_id: int, shop_id: int | None):
        emp = client.post(
            "/api/v1/org/employees",
            headers=auth_headers,
            json={
                "name": name,
                "gender": "男",
                "id_card": id_card,
                "phone": phone,
                "address": "山西太原",
            },
        ).get_json()["data"]
        if shop_id is not None:
            client.post(
                "/api/v1/org/shop-charges",
                headers=auth_headers,
                json={"employee_id": emp["id"], "shop_id": shop_id},
            )
        client.post(
            "/api/v1/auth/users",
            headers=auth_headers,
            json={
                "username": username,
                "password": "Password123!",
                "employee_id": emp["id"],
                "role_ids": [role_id],
            },
        )
        token = client.post(
            "/api/v1/auth/login",
            json={ "username": username, "password": "Password123!"},
        ).get_json()["data"]["access_token"]
        return {"Authorization": f"Bearer {token}"}

    headers_a = _create_user("业务甲", "sales_pool_a", "140101199101011111", "13800001111", sales_role["id"], shop_a["id"])
    headers_b = _create_user("业务乙", "sales_pool_b", "140101199202022222", "13800002222", sales_role["id"], shop_b["id"])
    headers_mgr = _create_user("张经理", "mgr_pool_1", "140101199003033333", "13800003333", mgr_role["id"], None)

    # 3. Sales A creates private customer (auto-assigned to shop_a) with interested_products
    c_a_resp = client.post(
        "/api/v1/partners/customers",
        headers=headers_a,
        json={
            "customer_type": 2,
            "customer_name": "A店专属客户",
            "phone": "13911110001",
            "interested_products": ["人参提取物", "迷迭香提取物", "人参提取物"],
        },
    )
    assert c_a_resp.status_code == 201
    c_a = c_a_resp.get_json()["data"]
    assert c_a["owner_shop_id"] == shop_a["id"]
    assert c_a["owner_shop_name"] == "星尘A店"
    assert c_a["is_public_pool"] == 0
    assert c_a["interested_products"] == ["人参提取物", "迷迭香提取物"]

    # 4. Sales B creates private customer (auto-assigned to shop_b)
    c_b = client.post(
        "/api/v1/partners/customers",
        headers=headers_b,
        json={
            "customer_type": 2,
            "customer_name": "B店专属客户",
            "phone": "13911110002",
            "interested_products": ["黄芪提取物"],
        },
    ).get_json()["data"]
    assert c_b["owner_shop_id"] == shop_b["id"]

    # 5. Sales A creates a direct public-pool customer (customer_type=3)
    c_pub_resp = client.post(
        "/api/v1/partners/customers",
        headers=headers_a,
        json={
            "customer_type": 3,
            "customer_name": "公海意向大客户",
            "phone": "13911110003",
            "interested_products": ["灵芝孢子粉"],
        },
    )
    assert c_pub_resp.status_code == 201
    c_pub = c_pub_resp.get_json()["data"]
    assert c_pub["is_public_pool"] == 1
    assert c_pub["owner_shop_id"] is None

    # 6. Visibility check:
    # Sales A sees c_a + c_pub, NOT c_b
    list_a_ids = {
        x["id"]
        for x in client.get("/api/v1/partners/customers", headers=headers_a).get_json()["data"]["items"]
    }
    assert c_a["id"] in list_a_ids
    assert c_pub["id"] in list_a_ids
    assert c_b["id"] not in list_a_ids
    assert client.get(f"/api/v1/partners/customers/{c_b['id']}", headers=headers_a).status_code == 403

    # Sales B sees c_b + c_pub, NOT c_a
    list_b_ids = {
        x["id"]
        for x in client.get("/api/v1/partners/customers", headers=headers_b).get_json()["data"]["items"]
    }
    assert c_b["id"] in list_b_ids
    assert c_pub["id"] in list_b_ids
    assert c_a["id"] not in list_b_ids

    # Manager and Admin see ALL 3
    for h in (headers_mgr, auth_headers):
        all_ids = {
            x["id"]
            for x in client.get("/api/v1/partners/customers", headers=h).get_json()["data"]["items"]
        }
        assert {c_a["id"], c_b["id"], c_pub["id"]}.issubset(all_ids)

    # Keyword search by interested_products works
    kw_ids = {
        x["id"]
        for x in client.get("/api/v1/partners/customers?keyword=迷迭香", headers=headers_a).get_json()["data"]["items"]
    }
    assert kw_ids == {c_a["id"]}

    # 7. Sales A releases c_a to public pool -> now Sales B can see it
    rel_resp = client.post(f"/api/v1/partners/customers/{c_a['id']}/release", headers=headers_a)
    assert rel_resp.status_code == 200
    assert rel_resp.get_json()["data"]["is_public_pool"] == 1
    assert rel_resp.get_json()["data"]["owner_shop_id"] is None

    list_b_after_rel = {
        x["id"]
        for x in client.get("/api/v1/partners/customers?pool_scope=PUBLIC", headers=headers_b).get_json()["data"]["items"]
    }
    assert c_a["id"] in list_b_after_rel

    # 8. Sales B claims c_a -> belongs to shop_b, no longer visible to Sales A
    claim_resp = client.post(f"/api/v1/partners/customers/{c_a['id']}/claim", headers=headers_b, json={})
    assert claim_resp.status_code == 200
    claimed = claim_resp.get_json()["data"]
    assert claimed["is_public_pool"] == 0
    assert claimed["owner_shop_id"] == shop_b["id"]

    list_a_after_claim = {
        x["id"]
        for x in client.get("/api/v1/partners/customers", headers=headers_a).get_json()["data"]["items"]
    }
    assert c_a["id"] not in list_a_after_claim


def test_customer_follow_up_overdue_timeline_and_manager_supervision(client, auth_headers):
    eid = _ensure_entity_id(client, auth_headers)
    shop_a = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "跟进A店", "platform": "1688"},
    ).get_json()["data"]
    shop_b = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": eid, "shop_name": "跟进B店", "platform": "1688"},
    ).get_json()["data"]

    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    mgr_role = next(r for r in roles if r["role_code"] == "sales_manager")

    def _mk_user(name: str, username: str, id_card: str, phone: str, role_id: int, shop_id: int | None):
        emp = client.post(
            "/api/v1/org/employees",
            headers=auth_headers,
            json={
                "name": name,
                "gender": "女",
                "id_card": id_card,
                "phone": phone,
                "address": "山西太原",
            },
        ).get_json()["data"]
        if shop_id is not None:
            client.post(
                "/api/v1/org/shop-charges",
                headers=auth_headers,
                json={"employee_id": emp["id"], "shop_id": shop_id},
            )
        client.post(
            "/api/v1/auth/users",
            headers=auth_headers,
            json={
                "username": username,
                "password": "Password123!",
                "employee_id": emp["id"],
                "role_ids": [role_id],
            },
        )
        token = client.post(
            "/api/v1/auth/login",
            json={ "username": username, "password": "Password123!"},
        ).get_json()["data"]["access_token"]
        return emp["id"], {"Authorization": f"Bearer {token}"}

    emp_a, headers_a = _mk_user("跟进员甲", "fu_sales_a", "140101199501011111", "13600001111", sales_role["id"], shop_a["id"])
    _emp_b, headers_b = _mk_user("跟进员乙", "fu_sales_b", "140101199502022222", "13600002222", sales_role["id"], shop_b["id"])
    _emp_m, headers_mgr = _mk_user("督导经理", "fu_mgr_1", "140101198803033333", "13600003333", mgr_role["id"], None)

    cust_a = client.post(
        "/api/v1/partners/customers",
        headers=headers_a,
        json={"customer_type": 2, "customer_name": "跟进测试客户A", "phone": "13511112222"},
    ).get_json()["data"]

    # 1. Sales A logs follow-up with overdue next_follow_at & extra interested product
    past_dt = (date.today() - timedelta(days=3)).isoformat() + "T10:00:00"
    fu_resp = client.post(
        f"/api/v1/partners/customers/{cust_a['id']}/follow-ups",
        headers=headers_a,
        json={
            "follow_type": "QUOTE",
            "stage": "QUOTED",
            "content": "已发送人参提取物 10:1 报价单，客户反馈价格可谈",
            "next_follow_at": past_dt,
            "next_plan": "电话回访确认样品需求",
            "interested_products": ["人参提取物 10:1"],
        },
    )
    assert fu_resp.status_code == 201
    fu = fu_resp.get_json()["data"]
    assert fu["stage"] == "QUOTED"
    assert fu["employee_id"] == emp_a

    # 2. Customer list reflects overdue flag + OVERDUE filter finds it
    overdue_items = client.get(
        "/api/v1/partners/customers?follow_status=OVERDUE", headers=headers_a
    ).get_json()["data"]["items"]
    assert len(overdue_items) == 1
    assert overdue_items[0]["id"] == cust_a["id"]
    assert overdue_items[0]["is_follow_overdue"] is True
    assert overdue_items[0]["follow_overdue_days"] >= 3
    assert "人参提取物 10:1" in overdue_items[0]["interested_products"]

    # 3. 360° timeline works for Sales A, blocked (403) for Sales B
    tl_a = client.get(f"/api/v1/partners/customers/{cust_a['id']}/timeline", headers=headers_a)
    assert tl_a.status_code == 200
    assert any(e["event_type"] == "FOLLOW_UP" for e in tl_a.get_json()["data"]["events"])
    assert client.get(f"/api/v1/partners/customers/{cust_a['id']}/timeline", headers=headers_b).status_code == 403

    # 4. Sales B feed does NOT leak Sales A's private customer follow-up
    feed_b = client.get("/api/v1/partners/follow-ups", headers=headers_b).get_json()["data"]["items"]
    assert all(x["id"] != fu["id"] for x in feed_b)

    # 5. Manager sees full feed and employee supervision summary
    feed_mgr = client.get("/api/v1/partners/follow-ups", headers=headers_mgr).get_json()["data"]["items"]
    assert any(x["id"] == fu["id"] for x in feed_mgr)
    sum_mgr = client.get("/api/v1/partners/follow-ups/summary", headers=headers_mgr).get_json()["data"]
    assert sum_mgr["can_view_all"] is True
    assert sum_mgr["overview"]["total_follow_ups"] >= 1
    assert sum_mgr["overview"]["overdue_count"] >= 1
    emp_a_stat = next(e for e in sum_mgr["employees"] if e["employee_id"] == emp_a)
    assert emp_a_stat["follow_up_count"] == 1
    assert emp_a_stat["quoted_or_sampling_count"] == 1
    assert emp_a_stat["overdue_customer_count"] == 1

    # 6. Tamper-proof: Sales A cannot delete follow-up (403), Manager can delete (200)
    assert client.delete(f"/api/v1/partners/follow-ups/{fu['id']}", headers=headers_a).status_code == 403
    assert client.delete(f"/api/v1/partners/follow-ups/{fu['id']}", headers=headers_mgr).status_code == 200


def test_order_and_sample_custom_units(client, auth_headers):
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "单位测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "单位测试客户", "phone": "13799998888"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "玫瑰精油", "cas_no": "8007-01-0"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/瓶", "sku_code": "ROSE-1KG"},
    ).get_json()["data"]

    # Sample order with 10g & 50ml custom units
    smp_resp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": cust["id"],
            "items": [
                {"sku_id": sku["id"], "quantity": 10, "unit": "g", "sample_fee": "0.00"},
                {"sku_id": sku["id"], "quantity": 50, "unit": "ml", "sample_fee": "20.00"},
            ],
        },
    )
    assert smp_resp.status_code == 201
    smp_detail = client.get(
        f"/api/v1/fulfillment/samples/{smp_resp.get_json()['data']['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    assert [(float(i["quantity"]), i["unit"]) for i in smp_detail["items"]] == [
        (10.0, "g"),
        (50.0, "ml"),
    ]

    # 重量单位 g 可换算到基准单位 kg，允许下单并按 g 展示
    ord_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": True,
            "items": [
                {"sku_id": sku["id"], "quantity": 500, "unit": "g", "unit_price": "1.20"},
            ],
        },
    )
    assert ord_resp.status_code == 201
    ord_detail = client.get(
        f"/api/v1/orders/{ord_resp.get_json()['data']['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    assert [(float(i["quantity"]), i["unit"]) for i in ord_detail["items"]] == [
        (500.0, "g"),
    ]

    # 未配置密度/体积辅助单位时，ml 与 kg 跨量纲，手工定价下单必须直接拦截，
    # 避免绕过成本校验并生成无法出库的订单。
    incompatible_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": True,
            "items": [
                {"sku_id": sku["id"], "quantity": 100, "unit": "ml", "unit_price": "2.50"},
            ],
        },
    )
    assert incompatible_resp.status_code == 400
    assert "无法换算为库存基准单位" in incompatible_resp.get_json()["message"]


def test_warehouse_flexible_sku_and_many_to_one_delivery(client, auth_headers):
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": _ensure_entity_id(client, auth_headers), "shop_name": "灵活发货测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-FLEX", "warehouse_name": "灵活配货仓"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "灵活发货客户", "phone": "13877776666"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "黄芪提取物", "cas_no": "84687-43-4"},
    ).get_json()["data"]
    sku_order = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "AST-1KG"},
    ).get_json()["data"]
    sku_500g = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "500g/袋",
            "sku_code": "AST-500G",
            "aux_unit": "袋",
            "unit_conversion": "0.5000",
        },
    ).get_json()["data"]
    sku_250g = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "250g/罐",
            "sku_code": "AST-250G",
            "aux_unit": "罐",
            "unit_conversion": "0.2500",
        },
    ).get_json()["data"]

    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-FLEX-01", "supplier_name": "灵活发货原料供应商"},
    ).get_json()["data"]

    # Stock ONLY sku_500g (10) and sku_250g (10); sku_order has 0 stock!
    for sku_id, lot in ((sku_500g["id"], "LOT-500G"), (sku_250g["id"], "LOT-250G")):
        ib = client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": wh["id"],
                "supplier_id": sup["id"],
                "sku_id": sku_id,
                "batch_no": lot,
                "qty": 10,
                "unit_price": "50.00",
            },
        )
        assert ib.status_code == 201

    # Customer orders 1 kg of sku_order
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": True,
            "items": [{"sku_id": sku_order["id"], "quantity": 1, "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    order_detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    oi_id = order_detail["items"][0]["id"]

    # Warehouse ships 2 DIFFERENT SKUs (many-to-1) linked to that single order item:
    # 1x sku_500g (500g) + 2x sku_250g (250g each), and marks order completed
    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-FLEX-001",
            "shipping_cost": "18.00",
            "mark_completed": True,
            "items": [
                {
                    "order_item_id": oi_id,
                    "sku_id": sku_500g["id"],
                    "quantity": 1,
                    "unit": "袋",
                    "remark": "500g大袋",
                },
                {
                    "order_item_id": oi_id,
                    "sku_id": sku_250g["id"],
                    "quantity": 2,
                    "unit": "罐",
                    "remark": "250g小罐x2",
                },
            ],
        },
    )
    assert ship_resp.status_code == 201
    dn_id = ship_resp.get_json()["data"]["id"]

    # Delivery detail returns both substituted lines linked to oi_id
    dn_detail = client.get(f"/api/v1/fulfillment/deliveries/{dn_id}", headers=auth_headers).get_json()["data"]
    assert len(dn_detail["items"]) == 2
    assert all(it["order_item_id"] == oi_id for it in dn_detail["items"])
    assert all(it["is_substituted"] is True for it in dn_detail["items"])
    assert {(it["sku_id"], float(it["quantity"]), it["unit"]) for it in dn_detail["items"]} == {
        (sku_500g["id"], 1.0, "袋"),
        (sku_250g["id"], 2.0, "罐"),
    }

    batches = client.get(
        f"/api/v1/inventory/batches?warehouse_id={wh['id']}", headers=auth_headers
    ).get_json()["data"]
    avail_by_sku = {b["sku_id"]: float(b["available_qty"]) for b in batches}
    assert avail_by_sku[sku_500g["id"]] == 9.5
    assert avail_by_sku[sku_250g["id"]] == 9.5

    # Order status transitioned to DELIVERED
    final_order = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert final_order["order_status"] == "DELIVERED"

    # Also verify metric unit conversion on FEFO deduction: 500 g from kg-stocked SKU deducts 0.5 kg
    order2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": True,
            "items": [{"sku_id": sku_500g["id"], "quantity": 1, "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    oi2_id = client.get(f"/api/v1/orders/{order2['id']}", headers=auth_headers).get_json()["data"]["items"][0]["id"]
    ship2 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order2["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "中通速运",
            "shipping_cost": "10.00",
            "items": [
                {"order_item_id": oi2_id, "sku_id": sku_500g["id"], "quantity": 500, "unit": "g"},
                {"order_item_id": oi2_id, "sku_id": sku_250g["id"], "quantity": 500, "unit": "g"},
            ],
        },
    )
    assert ship2.status_code == 201
    batches2 = client.get(
        f"/api/v1/inventory/batches?warehouse_id={wh['id']}", headers=auth_headers
    ).get_json()["data"]
    avail2 = {b["sku_id"]: float(b["available_qty"]) for b in batches2}
    assert avail2[sku_500g["id"]] == 9.0
    assert avail2[sku_250g["id"]] == 9.0
