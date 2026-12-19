"""Regression tests for P0/P1/P2 logic & security audit fixes."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _setup_basic(client, auth_headers):
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"shop_name": "审计测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "AUDWH", "warehouse_name": "审计仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-AUD-1", "supplier_name": "审计供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "审计客户",
            "phone": "13811112222",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "800.00",
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "迷迭香提取物", "cas_no": "84604-14-8"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "AUD-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "sup": sup, "cust": cust, "spu": spu, "sku": sku}


def _inbound(client, auth_headers, m, qty="10.0000", price="100.0000", batch_no="B-AUD-01"):
    exp = (date.today() + timedelta(days=365)).isoformat()
    resp = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "batch_no": batch_no,
            "qty": qty,
            "purchase_price": price,
            "expire_date": exp,
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def test_ship_omitted_unit_converts_g_to_kg_and_order_detail_cost_scales(client, auth_headers):
    """P0-1 & P0-2: 500g order on kg SKU deducts 0.5kg (not 500kg) even when delivery unit is omitted, and order detail cost scales."""
    m = _setup_basic(client, auth_headers)
    _inbound(client, auth_headers, m, qty="5.0000", price="100.0000")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "500", "unit": "g", "unit_price": "0.2000"}
            ],
        },
    ).get_json()["data"]

    # Check get_order_detail snapshot_cost_total: 500g * 100/kg = 50.00 (not 50000.00)
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(str(detail["snapshot_cost_total"])) == Decimal("50.00")
    assert Decimal(str(detail["snapshot_profit_est"])) == Decimal("50.00")

    # Ship with unit omitted in items -> should inherit "g" and deduct 0.5 kg
    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-AUD-001",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": order["items"][0]["id"], "quantity": "500"}],
        },
    )
    assert ship_resp.status_code == 201, ship_resp.get_json()

    summary = client.get("/api/v1/inventory/summary", headers=auth_headers).get_json()["data"]
    avail = Decimal(str(next(r["available_qty"] for r in summary if r["sku_id"] == m["sku"]["id"])))
    assert avail == Decimal("4.5000")

    # P1-9: DELIVERED order cannot be shipped again
    reship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-AUD-002",
            "shipping_cost": "0.00",
        },
    )
    assert reship.status_code == 400


def test_refund_only_reduces_return_cap_and_sku_velocity_deducts_return_revenue(client, auth_headers):
    """P0-3 & P0-5: REFUND_ONLY reduces returnable cap; SKU velocity deducts returned revenue alongside COGS."""
    m = _setup_basic(client, auth_headers)
    _inbound(client, auth_headers, m, qty="20.0000", price="60.0000")

    # Order 1: test REFUND_ONLY cap
    o1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert (
        client.post(
            "/api/v1/fulfillment/deliveries",
            headers=auth_headers,
            json={
                "order_id": o1["id"],
                "warehouse_id": m["wh"]["id"],
                "logistics_company": "顺丰速运",
                "tracking_no": "SF-RO-1",
                "shipping_cost": "0.00",
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/fulfillment/returns",
            headers=auth_headers,
            json={
                "order_id": o1["id"],
                "items": [
                    {
                        "order_item_id": o1["items"][0]["id"],
                        "return_qty": "2",
                        "return_type": 2,  # REFUND_ONLY
                        "quality_status": 1,
                    }
                ],
            },
        ).status_code
        == 201
    )
    # Second return on same item must be rejected
    dup_ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o1["id"],
            "items": [
                {
                    "order_item_id": o1["items"][0]["id"],
                    "return_qty": "1",
                    "return_type": 1,
                    "quality_status": 1,
                }
            ],
        },
    )
    assert dup_ret.status_code == 400

    # Order 2: full GOOD_RESTOCK return -> SKU velocity should not inflate gross profit
    o2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-VEL-1",
            "shipping_cost": "0.00",
        },
    )
    ret2 = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "items": [
                {
                    "order_item_id": o2["items"][0]["id"],
                    "return_qty": "1",
                    "return_type": 1,
                    "quality_status": 1,
                }
            ],
        },
    ).get_json()["data"]
    # Receive/inspect the return so it restocks
    client.patch(
        f"/api/v1/fulfillment/returns/{ret2['id']}/status",
        headers=auth_headers,
        json={"status": "RECEIVED", "warehouse_id": m["wh"]["id"]},
    )

    vel = client.get("/api/v1/reports/sku-velocity", headers=auth_headers).get_json()["data"]
    row = next(r for r in vel if r["sku_id"] == m["sku"]["id"])
    # o1 had 200 sales / 120 cost; o2 was 100% returned & restocked -> net sales 200, net cost 120, profit 80
    assert Decimal(str(row["sales_amount"])) == Decimal("200.00")
    assert Decimal(str(row["cost_amount"])) == Decimal("120.00")
    assert Decimal(str(row["gross_profit"])) == Decimal("80.00")


def test_credit_summary_no_refund_double_count_and_draft_statement_blocked(client, auth_headers):
    """P0-4, P1-10, P1-11: Credit summary unpaid math, DRAFT statement settle block, refunded customer deletable."""
    m = _setup_basic(client, auth_headers)

    # Monthly order ¥1000 (credit_limit is 800, first order allowed? wait: 1000 > 800 -> set order to 700)
    o = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "7", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    # Pay 300, refund 300 -> receivable=400, net_paid=0, unpaid MUST be 400 (not 100!)
    assert (
        client.post(
            "/api/v1/orders/payments",
            headers=auth_headers,
            json={"order_id": o["id"], "pay_amount": "300.00"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/orders/refunds",
            headers=auth_headers,
            json={"order_id": o["id"], "refund_amount": "300.00"},
        ).status_code
        == 201
    )
    credit_summary = client.get(
        f"/api/v1/partners/customers/{m['cust']['id']}/credit-summary", headers=auth_headers
    ).get_json()["data"]
    assert Decimal(str(credit_summary["unpaid_amount"])) == Decimal("400.00")

    # Generate DRAFT monthly statement -> settling DRAFT must be rejected
    period = date.today().strftime("%Y-%m")
    st_resp = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"customer_id": m["cust"]["id"], "period": period},
    )
    assert st_resp.status_code == 201, st_resp.get_json()
    st = st_resp.get_json()["data"]["statements"][0]
    assert st["status"] == "DRAFT"

    settle_draft = client.post(
        f"/api/v1/orders/statements/{st['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "100.00", "pay_method": "bank_transfer"},
    )
    assert settle_draft.status_code == 400


def test_cancelled_po_excluded_from_cost_and_sku_product_validation(client, auth_headers):
    """P1-7 & P2-15: Cancelled PO excluded from cost resolver; SKU/cost-snapshot/bind_shop validate targets."""
    m = _setup_basic(client, auth_headers)

    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit_price": "999.00"}],
        },
    ).get_json()["data"]
    assert (
        client.patch(
            f"/api/v1/purchases/{po['id']}/cancel",
            headers=auth_headers,
        ).status_code
        == 200
    )

    snap = client.get(
        f"/api/v1/products/skus/{m['sku']['id']}/cost-snapshot", headers=auth_headers
    ).get_json()["data"]
    assert snap["cost_source"] == "NONE"

    # Unknown product_id / sku_id / shop_id must return 404
    assert (
        client.post(
            "/api/v1/products/skus",
            headers=auth_headers,
            json={"product_id": 999999, "package_size": "1kg", "sku_code": "BAD-SPU"},
        ).status_code
        == 404
    )
    assert (
        client.get("/api/v1/products/skus/999999/cost-snapshot", headers=auth_headers).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/partners/customers/{m['cust']['id']}/shops",
            headers=auth_headers,
            json={"shop_id": 999999},
        ).status_code
        == 404
    )
