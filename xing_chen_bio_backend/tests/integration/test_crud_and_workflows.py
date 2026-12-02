"""Integration tests covering RBAC, Org/Product/Partner CRUD, DROP_SHIP, merge, and state flows."""

from __future__ import annotations

from datetime import date, timedelta


def test_rbac_user_role_permission_flow(client, auth_headers):
    perm = client.post(
        "/api/v1/auth/permissions",
        headers=auth_headers,
        json={
            "perm_code": "order:write",
            "perm_name": "创建和编辑订单",
            "resource": "order",
            "action": "write",
        },
    ).get_json()["data"]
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
        json={"company_code": "XC001", "username": "sales_wang", "password": "Password123!"},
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
        json={"shop_name": "星辰抖音小店", "platform": "DOUYIN"},
    ).get_json()["data"]
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_name": "山东直发原料厂"},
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

    # Sample order lifecycle
    sample = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": c1["id"],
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
        json={"supplier_name": "华东一般纳税人原料厂"},
    )
    assert resp1.status_code == 201
    sup_general = resp1.get_json()["data"]
    assert sup_general["taxpayer_type"] == "GENERAL"

    # Explicit SMALL_SCALE
    resp2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_name": "城南小规模贸易商行", "taxpayer_type": "SMALL_SCALE"},
    )
    assert resp2.status_code == 201
    sup_small = resp2.get_json()["data"]
    assert sup_small["taxpayer_type"] == "SMALL_SCALE"

    # Invalid value rejected
    bad = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_name": "非法资质厂", "taxpayer_type": "UNKNOWN"},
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
        json={"shop_name": "分页测试店铺", "platform": "OFFLINE"},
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
        json={"supplier_name": "采购人测试供应商"},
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
        json={"company_code": "XC001", "username": "buyer_no_emp", "password": "Password123!"},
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
        json={"shop_name": "星辰旗舰店", "platform": "TMALL"},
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
    assert order["shop_name"] == "星辰旗舰店"
    assert order["customer_name"] == "蓝海生物客户"
    assert order["employee_name"] == "张经理"

    # PENDING status is no longer accepted as a filter
    bad_status = client.get("/api/v1/orders?order_status=PENDING", headers=auth_headers)
    assert bad_status.status_code == 422

    # List & detail both include enriched names
    listed = client.get("/api/v1/orders?order_status=PAID", headers=auth_headers).get_json()["data"]["items"]
    assert listed[0]["shop_name"] == "星辰旗舰店"
    assert listed[0]["customer_name"] == "蓝海生物客户"
    assert listed[0]["employee_name"] == "张经理"

    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["shop_name"] == "星辰旗舰店"
    assert detail["customer_name"] == "蓝海生物客户"
    assert detail["employee_name"] == "张经理"


def test_delivery_requires_logistics_company_enum_and_shipping_cost(client, auth_headers):
    """POST /api/v1/fulfillment/deliveries requires valid LogisticsCompany enum and shipping_cost."""
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"shop_name": "物流校验店", "platform": "OFFLINE"},
    ).get_json()["data"]
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_name": "物流校验供应商"},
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
        json={"company_code": "XC001", "username": "staff_user", "password": "Password123!"},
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
        json={"shop_name": "离职拦截测试店", "platform": "OFFLINE"},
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
        json={"shop_name": "打样测试店", "platform": "1688"},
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
        json={"supplier_name": "入库校验供应商"},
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
    platform_shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"shop_name": "阿里1688旗舰店", "platform": "1688"},
    ).get_json()["data"]
    offline_shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"shop_name": "线下大客户部", "platform": "OFFLINE"},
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
        json={"shop_name": "分批发货测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh1 = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-SP-1", "warehouse_name": "杭州一号仓"},
    ).get_json()["data"]
    sup1 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_name": "华南代发原料厂"},
    ).get_json()["data"]
    sup2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_name": "华东代发原料厂"},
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
