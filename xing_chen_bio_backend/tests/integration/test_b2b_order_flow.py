"""End-to-end B2B flow test aligned 1:1 with `xing_chen_bio` MySQL schema."""

from __future__ import annotations

from datetime import date, timedelta


def test_end_to_end_b2b_erp_flow(client, auth_headers):
    early_expire = (date.today() + timedelta(days=60)).isoformat()
    late_expire = (date.today() + timedelta(days=365)).isoformat()

    # 1. Setup org: legal entity, two shops (1688 & TMALL), one warehouse, one sales employee + shop charge
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "星尘测试主体"},
    ).get_json()["data"]
    shop_1688 = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "星尘1688旗舰店", "platform": "1688"},
    ).get_json()["data"]
    shop_tmall = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "星尘天猫原料店", "platform": "TMALL"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH01", "warehouse_name": "上海奉贤原料仓"},
    ).get_json()["data"]
    sales_emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "李销售",
            "gender": "男",
            "id_card": "310101199102031234",
            "phone": "13900139000",
            "address": "上海市奉贤区",
        },
    ).get_json()["data"]

    charge_resp = client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"employee_id": sales_emp["id"], "shop_id": shop_1688["id"]},
    )
    assert charge_resp.status_code == 201

    # 2. Create global Product SPU & SKU (company_id=0 shared catalog)
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={
            "product_name": "透明质酸钠（玻尿酸原料）",
            "product_alias": "玻尿酸",
            "mesh_size": "200目",
            "cas_no": "9067-32-7",
            "category": "保湿剂",
            "is_global": True,
        },
    ).get_json()["data"]
    assert spu["company_id"] == 0

    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/铝箔袋",
            "sku_code": "HA-200M-1KG",
            "base_unit": "kg",
            "aux_unit": "袋",
            "unit_conversion": "1.0000",
            "purity": "99.50",
            "is_global": True,
        },
    ).get_json()["data"]

    # 3. Create supplier, quote, purchase order, and receive two batches with different expire_date
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-B2B-01", "supplier_name": "华熙原料供应厂", "contact_person": "王厂长"},
    ).get_json()["data"]
    quote = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={
            "supplier_id": supplier["id"],
            "sku_id": sku["id"],
            "quote_price": "400.0000",
            "min_order_qty": "5.0000",
        },
    ).get_json()["data"]

    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": supplier["id"],
            "warehouse_id": wh["id"],
            "items": [
                {
                    "sku_id": sku["id"],
                    "quote_id": quote["id"],
                    "quantity": "20",
                    "unit_price": "400.00",
                }
            ],
        },
    ).get_json()["data"]
    po_item_id = po["items"][0]["id"]

    rec_resp = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "ZTO202612020001",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "5",
                    "batch_no": "LOT-EARLY",
                    "goods_name": "透明质酸钠",
                    "spec": "1kg/袋",
                    "weight": "5.0000",
                    "expire_date": early_expire,
                },
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "15",
                    "batch_no": "LOT-LATE",
                    "goods_name": "透明质酸钠",
                    "spec": "1kg/袋",
                    "weight": "15.0000",
                    "expire_date": late_expire,
                },
            ],
        },
    )
    assert rec_resp.status_code == 200
    assert rec_resp.get_json()["data"]["purchase_order"]["status"] == 3  # ALL_INBOUND

    # 4. Create B2B factory customer with multi-purchaser contacts (`company_contact`)
    cust_resp = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 1,
            "customer_name": "广州美妆代工厂",
            "license_name": "广州美妆生物科技有限公司",
            "credit_code": "91440101MA59XXXXXX",
            "contact_person": "陈采购",
            "phone": "13800138000",
            "level": "VIP",
            "contacts": [
                {"contact_name": "陈采购", "contact_phone": "13800138001", "position": "采购经理"},
                {"contact_name": "周研发", "contact_phone": "13800138002", "position": "研发工程师"},
            ],
        },
    )
    assert cust_resp.status_code == 201
    customer = cust_resp.get_json()["data"]

    # Deduplication rejects duplicate credit_code or name
    dup_resp = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_name": "另一名称",
            "license_name": "另一名称有限公司",
            "credit_code": "91440101MA59XXXXXX",
            "contact_person": "张经理",
            "phone": "13800138999",
        },
    )
    assert dup_resp.status_code == 409

    # 5. Place two orders across two shops (1688 auto-infers sales_emp via employee_shop_charge!)
    order1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop_1688["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-2026-0001",
            "items": [{"sku_id": sku["id"], "quantity": "8", "unit_price": "650.00"}],
        },
    ).get_json()["data"]
    assert order1["employee_id"] == sales_emp["id"]
    assert order1["attribution_source"] == "employee_shop_charge"
    assert order1["pay_amount"] == "5200.00"

    order2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop_tmall["id"],
            "customer_id": customer["id"],
            "platform_order_no": "TMALL-2026-0002",
            "paid": False,
            "items": [{"sku_id": sku["id"], "quantity": "2", "unit_price": "680.00"}],
        },
    ).get_json()["data"]
    assert order2["pay_amount"] == "1360.00"

    # 6. Ship order1 via SELF FEFO (5kg LOT-EARLY + 3kg LOT-LATE = 3200.00 COGS)
    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order1["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF1234567890",
            "shipping_cost": "35.00",
        },
    )
    assert ship_resp.status_code == 201
    ship_data = ship_resp.get_json()["data"]
    assert len(ship_data["batch_allocations"]) == 2
    assert ship_data["shipment_cost_amount"] == "3200.00"

    # 7. Sales return (1kg GOOD_RESTOCK) + Refund (650.00)
    ret_resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order1["id"],
            "warehouse_id": wh["id"],
            "return_reason": "客户多订退回",
            "items": [
                {
                    "order_item_id": order1["items"][0]["id"],
                    "return_qty": "1",
                    "return_type": 1,
                    "quality_status": 1,
                }
            ],
        },
    )
    assert ret_resp.status_code == 201
    ret_note = ret_resp.get_json()["data"]

    ref_resp = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order1["id"],
            "return_id": ret_note["id"],
            "refund_amount": "650.00",
        },
    )
    assert ref_resp.status_code == 201

    # 8. Cross-shop stats should show 2 shops and net amount after refund
    stats = client.get(
        f"/api/v1/partners/customers/{customer['id']}/cross-shop-stats",
        headers=auth_headers,
    ).get_json()["data"]
    assert stats["shop_count"] == 2

    # 9. Payment on unpaid order2 and Dashboard summary
    pay_resp = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order2["id"], "pay_amount": "1360.00"},
    )
    assert pay_resp.status_code == 201

    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert dash["order_count"] == 2
    assert dash["repurchase_customers"] == 1
    assert dash["shipping_cost"] == "35.00"
