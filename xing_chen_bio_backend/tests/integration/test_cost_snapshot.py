"""Integration test verifying transparent cost catalog, markup pricing, and snapshot immutability."""

from __future__ import annotations

from datetime import date, timedelta


def test_sales_markup_and_immutable_cost_snapshot(client, auth_headers):
    future_expire = (date.today() + timedelta(days=300)).isoformat()

    # 1. Setup legal entity, shop, warehouse, supplier, SPU, SKU
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "成本测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "星尘大客户部", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-COST", "warehouse_name": "成本测试仓"},
    ).get_json()["data"]
    supplier = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-COST-01", "supplier_name": "源头原料厂"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "二裂酵母发酵产物溶胞物"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/瓶", "sku_code": "BIFIDA-1KG"},
    ).get_json()["data"]

    # 2. Inbound initial batch at cost ¥300.00/kg
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": supplier["id"],
            "batch_no": "LOT-300",
            "qty": "10",
            "purchase_price": "300.0000",
            "expire_date": future_expire,
        },
    )

    # 3. Sales rep checks live cost catalog -> sees ¥300.00 (BATCH)
    catalog = client.get("/api/v1/products/skus/cost-catalog", headers=auth_headers).get_json()["data"]
    entry = next(c for c in catalog if c["sku_id"] == sku["id"])
    assert entry["cost_price"] == "300.0000"
    assert entry["cost_source"] == "BATCH"
    assert entry["available_qty"] == "10.0000"

    customer = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "快照测试客户"},
    ).get_json()["data"]

    # 4. Sales rep places order by specifying markup_amount (+¥120) -> auto unit_price = ¥420
    order_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "items": [{"sku_id": sku["id"], "quantity": "2", "markup_amount": "120.00"}],
        },
    )
    assert order_resp.status_code == 201
    order = order_resp.get_json()["data"]
    assert order["pay_amount"] == "840.00"
    assert order["items"][0]["unit_price"] == "420.0000"
    assert order["items"][0]["cost_price_snapshot"] == "300.0000"
    assert order["items"][0]["cost_source"] == "BATCH"

    # 5. Later, a new expensive batch arrives at ¥900.00/kg -> live catalog cost increases
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": supplier["id"],
            "batch_no": "LOT-900",
            "qty": "10",
            "purchase_price": "900.0000",
            "expire_date": future_expire,
        },
    )
    snap_after = client.get(
        f"/api/v1/products/skus/{sku['id']}/cost-snapshot", headers=auth_headers
    ).get_json()["data"]
    assert snap_after["cost_price"] == "600.0000"  # weighted avg of 10@300 + 10@900

    # 6. Historical order's snapshot MUST remain permanently frozen at ¥300.00!
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["items"][0]["cost_price_snapshot"] == "300.0000"
    assert detail["items"][0]["unit_markup"] == "120.0000"
    assert detail["items"][0]["snapshot_line_profit"] == "240.00"
    assert detail["snapshot_cost_total"] == "600.00"
    assert detail["snapshot_profit_est"] == "240.00"
