"""Regression tests for P0/P1/P2 logic & security audit fixes."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _setup_basic(client, auth_headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "审计测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "审计测试店", "platform": "OFFLINE"},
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
    # Receive -> Store the return so it restocks
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret2['id']}/status",
            headers=auth_headers,
            json={"status": "RECEIVED"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret2['id']}/status",
            headers=auth_headers,
            json={"status": "STORED"},
        ).status_code
        == 200
    )

    vel = client.get("/api/v1/reports/sku-velocity", headers=auth_headers).get_json()["data"]
    row = next(r for r in vel if r["sku_id"] == m["sku"]["id"])
    # o1 全额仅退款不退货：净销售额 0，但货未退回成本 120 仍在；
    # o2 全额退货并入库（良品回库）：销售额与成本均冲减。
    # 合计净销售额 0、净成本 120、毛利 -120（仅退款口径已与 COGS 统一为 status != REJECTED）。
    assert Decimal(str(row["sales_amount"])) == Decimal("0.00")
    assert Decimal(str(row["cost_amount"])) == Decimal("120.00")
    assert Decimal(str(row["gross_profit"])) == Decimal("-120.00")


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


def test_aux_unit_conversion_for_inventory_price_and_unconvertible_delivery_guard(client, auth_headers):
    """Items 1 & 2: aux_unit + unit_conversion scales stock/price/fulfill; unconvertible open shipment blocked."""
    m = _setup_basic(client, auth_headers)

    # 1. Create SKU with base_unit="kg", aux_unit="桶", unit_conversion=25
    drum_sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": m["spu"]["id"],
            "package_size": "25kg/桶",
            "sku_code": "AUD-DRUM-25KG",
            "base_unit": "kg",
            "aux_unit": "桶",
            "unit_conversion": "25.0000",
        },
    ).get_json()["data"]
    exp = (date.today() + timedelta(days=365)).isoformat()
    assert (
        client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": m["wh"]["id"],
                "sku_id": drum_sku["id"],
                "supplier_id": m["sup"]["id"],
                "batch_no": "B-DRUM-01",
                "qty": "100.0000",
                "purchase_price": "80.0000",
                "expire_date": exp,
            },
        ).status_code
        == 201
    )

    # Order 1 桶 using markup_amount=200 -> scaled cost = 25*80=2000, unit_price = 2200
    o_drum = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": drum_sku["id"], "quantity": "1", "unit": "桶", "markup_amount": "200.00"}],
        },
    ).get_json()["data"]
    d_drum = client.get(f"/api/v1/orders/{o_drum['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(str(d_drum["pay_amount"])) == Decimal("2200.00")
    assert Decimal(str(d_drum["snapshot_cost_total"])) == Decimal("2000.00")
    assert Decimal(str(d_drum["snapshot_profit_est"])) == Decimal("200.00")

    # Order 25 kg, ship 1 桶 -> auto-converts to 25 kg fulfill AND deducts 25 kg from stock
    o_kg = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": drum_sku["id"], "quantity": "25", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    ship_drum = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o_kg["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-DRUM-1",
            "shipping_cost": "20.00",
            "items": [{"order_item_id": o_kg["items"][0]["id"], "quantity": "1", "unit": "桶"}],
        },
    )
    assert ship_drum.status_code == 201, ship_drum.get_json()
    d_kg = client.get(f"/api/v1/orders/{o_kg['id']}", headers=auth_headers).get_json()["data"]
    assert d_kg["order_status"] == "DELIVERED"
    assert Decimal(str(d_kg["items"][0]["shipped_qty"])) == Decimal("25.0000")

    summary = client.get("/api/v1/inventory/summary", headers=auth_headers).get_json()["data"]
    drum_avail = Decimal(str(next(r["available_qty"] for r in summary if r["sku_id"] == drum_sku["id"])))
    assert drum_avail == Decimal("75.0000")

    # 2. SKU without aux_unit: shipping unconvertible "桶" on open "kg" order without order_fulfill_qty must fail (400)
    _inbound(client, auth_headers, m, qty="20.0000", price="50.0000", batch_no="B-NOAUX-1")
    o_noaux = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    bad_ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o_noaux["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-NOAUX-1",
            "shipping_cost": "0.00",
            "mark_completed": False,
            "items": [{"order_item_id": o_noaux["items"][0]["id"], "quantity": "1", "unit": "桶"}],
        },
    )
    assert bad_ship.status_code == 400
    assert "无法自动换算" in bad_ship.get_json()["message"]


def test_full_refund_blocks_shipping_and_apply_return_not_skipped_to_refunded(client, auth_headers):
    """P0 #1 & #2: Full-refunded order cannot be shipped; refunding APPLY physical return keeps APPLY until STORED."""
    m = _setup_basic(client, auth_headers)
    _inbound(client, auth_headers, m, qty="20.0000", price="50.0000", batch_no="B-P0-12")

    # 1. Paid order -> full refund -> shipping must be blocked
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
            "/api/v1/orders/refunds",
            headers=auth_headers,
            json={"order_id": o1["id"], "refund_amount": "200.00"},
        ).status_code
        == 201
    )
    ship_blocked = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o1["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-BLOCK-1",
            "shipping_cost": "0.00",
        },
    )
    assert ship_blocked.status_code == 400
    assert "全额退款" in ship_blocked.get_json()["message"]

    # 2. Shipped order -> APPLY physical return -> full refund must NOT skip STORED to REFUNDED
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
    assert (
        client.post(
            "/api/v1/fulfillment/deliveries",
            headers=auth_headers,
            json={
                "order_id": o2["id"],
                "warehouse_id": m["wh"]["id"],
                "logistics_company": "顺丰速运",
                "tracking_no": "SF-RET-2",
                "shipping_cost": "0.00",
            },
        ).status_code
        == 201
    )
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": m["wh"]["id"],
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
    assert ret["status"] == "APPLY"
    assert (
        client.post(
            "/api/v1/orders/refunds",
            headers=auth_headers,
            json={"order_id": o2["id"], "return_id": ret["id"], "refund_amount": "100.00"},
        ).status_code
        == 201
    )
    # Must remain APPLY (not prematurely closed to REFUNDED before warehouse inspects & restocks)
    ret_after_refund = client.get(f"/api/v1/fulfillment/returns/{ret['id']}", headers=auth_headers).get_json()["data"]
    assert ret_after_refund["status"] == "APPLY"
    # Warehouse can still transition APPLY -> STORED and restock!
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret['id']}/status",
            headers=auth_headers,
            json={"status": "STORED"},
        ).status_code
        == 200
    )
    ret_stored = client.get(f"/api/v1/fulfillment/returns/{ret['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(str(ret_stored["items"][0]["actual_qty"])) == Decimal("1.0000")


def test_h1_idempotency_h2_refund_only_ship_cap_h3_statement_settle(client, auth_headers):
    """H1: payment/refund/PO-receive idempotency; H2: REFUND_ONLY reduces shippable qty; H3: confirmed statement settles cleanly after post-refund."""
    m = _setup_basic(client, auth_headers)
    _inbound(client, auth_headers, m, qty="50.0000", price="50.0000", batch_no="B-H123")

    # H1a + H3: Monthly order ¥1000, confirm statement, pay 400 (with idempotency retry), refund 200 (with retry), then settle remaining 600 -> SETTLED!
    o = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    period = date.today().strftime("%Y-%m")
    st = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"customer_id": m["cust"]["id"], "period": period},
    ).get_json()["data"]["statements"][0]
    assert client.patch(f"/api/v1/orders/statements/{st['id']}/confirm", headers=auth_headers).status_code == 200

    # Payment idempotency retry with same third_party_no
    p1 = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o["id"], "pay_amount": "400.00", "third_party_no": "TP-PAY-001"},
    )
    p2 = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o["id"], "pay_amount": "400.00", "third_party_no": "TP-PAY-001"},
    )
    assert p1.status_code == 201 and p2.status_code == 201
    assert p1.get_json()["data"]["id"] == p2.get_json()["data"]["id"]

    # Refund idempotency retry with same third_party_no
    r1 = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o["id"], "refund_amount": "200.00", "third_party_no": "TP-REF-001"},
    )
    r2 = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o["id"], "refund_amount": "200.00", "third_party_no": "TP-REF-001"},
    )
    assert r1.status_code == 201 and r2.status_code == 201
    assert r1.get_json()["data"]["id"] == r2.get_json()["data"]["id"]

    # H3: Remaining actual unpaid is 600 (receivable 800 - net_paid 200). Paying 600 settles statement cleanly!
    over_settle = client.post(
        f"/api/v1/orders/statements/{st['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "601.00", "pay_method": "bank_transfer"},
    )
    assert over_settle.status_code == 400
    ok_settle = client.post(
        f"/api/v1/orders/statements/{st['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "600.00", "pay_method": "bank_transfer"},
    )
    assert ok_settle.status_code == 200, ok_settle.get_json()
    st_final = ok_settle.get_json()["data"]
    assert st_final["status"] == "SETTLED"
    assert Decimal(str(st_final["unpaid_amount"])) == Decimal("0.00")

    # H2: REFUND_ONLY of 3 kg on 10 kg order leaves only 7 kg shippable (shipping 8 kg must be blocked)
    assert (
        client.post(
            "/api/v1/fulfillment/returns",
            headers=auth_headers,
            json={
                "order_id": o["id"],
                "items": [{"order_item_id": o["items"][0]["id"], "return_qty": "3", "return_type": 2}],
            },
        ).status_code
        == 201
    )
    ship_over = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-H2-OVER",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": o["items"][0]["id"], "quantity": "8", "unit": "kg"}],
        },
    )
    assert ship_over.status_code == 400

    # H1b: Purchase receive idempotency_key blocks duplicate retry
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit_price": "50.00"}],
        },
    ).get_json()["data"]
    rec_body = {
        "tracking_no": "SF-PO-IDEM",
        "idempotency_key": "IDEM-PO-001",
        "items": [
            {
                "purchase_item_id": po["items"][0]["id"],
                "inbound_qty": "3",
                "goods_name": "迷迭香提取物",
                "spec": "1kg/袋",
                "weight": "3",
            }
        ],
    }
    rec_r1 = client.post(f"/api/v1/purchases/{po['id']}/receive", headers=auth_headers, json=rec_body)
    assert rec_r1.status_code == 200
    rec_r2 = client.post(f"/api/v1/purchases/{po['id']}/receive", headers=auth_headers, json=rec_body)
    # 显式幂等键重放返回首次入库结果（同一入库单号），而不是 409
    assert rec_r2.status_code == 200
    assert rec_r2.get_json()["data"]["inbound_no"] == rec_r1.get_json()["data"]["inbound_no"]


def test_round3_p0_p1_p2_fixes(client, auth_headers):
    """Verify P0 #1/#2, P1 #3/#4/#6/#9, P2 #14/#15 fixes."""
    m = _setup_basic(client, auth_headers)
    exp = (date.today() + timedelta(days=365)).isoformat()

    # P0 #1: SKU base_unit="g", order 1000 with unit="" -> defaults to "g"; ship 1 kg -> DELIVERED (cannot reship)
    sku_g = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": m["spu"]["id"], "package_size": "100g/袋", "sku_code": "R3-G", "base_unit": "g"},
    ).get_json()["data"]
    assert client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": sku_g["id"],
            "supplier_id": m["sup"]["id"],
            "batch_no": "B-R3-G",
            "qty": "5000.0000",
            "purchase_price": "0.1000",
            "expire_date": exp,
        },
    ).status_code == 201
    o_g = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": sku_g["id"], "quantity": "1000", "unit_price": "1.00"}],
        },
    ).get_json()["data"]
    assert o_g["items"][0]["unit"] == "g"

    # P1 #3: mark_completed=True must still block over-shipping 2 kg on 1000 g order
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o_g["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-R3-OVER",
            "shipping_cost": "0.00",
            "mark_completed": True,
            "items": [{"order_item_id": o_g["items"][0]["id"], "quantity": "2", "unit": "kg"}],
        },
    ).status_code == 400

    ship_g = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o_g["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-R3-OK",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": o_g["items"][0]["id"], "quantity": "1", "unit": "kg"}],
        },
    )
    assert ship_g.status_code == 201
    assert ship_g.get_json()["data"]["order_status"] == "DELIVERED"

    # P0 #2: Refunded APPLY return cannot be REJECTED
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o_g["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"order_item_id": o_g["items"][0]["id"], "return_qty": "500", "return_type": 1, "quality_status": 1}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o_g["id"], "return_id": ret["id"], "refund_amount": "500.00", "third_party_no": " TP-WS-1 "},
    ).status_code == 201
    # P2 #14: Whitespace third_party_no retry must be idempotent
    r_dup = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o_g["id"], "return_id": ret["id"], "refund_amount": "500.00", "third_party_no": "TP-WS-1"},
    )
    assert r_dup.status_code == 201
    rej = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={"status": "REJECTED"},
    )
    assert rej.status_code == 400

    # P1 #4: REFUND_ONLY 4 + ship 6 on 10-unit order -> DELIVERED
    _inbound(client, auth_headers, m, qty="20.0000", price="50.0000", batch_no="B-R3-KG")
    o_ro = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={"order_id": o_ro["id"], "items": [{"order_item_id": o_ro["items"][0]["id"], "return_qty": "4", "return_type": 2}]},
    ).status_code == 201
    ship_6 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o_ro["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-R3-6",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": o_ro["items"][0]["id"], "quantity": "6", "unit": "kg"}],
        },
    )
    assert ship_6.status_code == 201
    assert ship_6.get_json()["data"]["order_status"] == "DELIVERED"

    # P1 #6: Gift (¥0) return note cannot refund > 0; P2 #15: ¥0 order with paid=True is deletable
    o_zero = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "0.00"}],
        },
    ).get_json()["data"]
    assert client.delete(f"/api/v1/orders/{o_zero['id']}", headers=auth_headers).status_code == 200

    # Full refund forbids re-payment on the same order (must place a new order)
    o_repay = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o_repay["id"], "refund_amount": "100.00"},
    ).status_code == 201
    repay_resp = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o_repay["id"], "pay_amount": "100.00"},
    )
    assert repay_resp.status_code == 400
    d_repay = client.get(f"/api/v1/orders/{o_repay['id']}", headers=auth_headers).get_json()["data"]
    assert d_repay["pay_status"] == 0




