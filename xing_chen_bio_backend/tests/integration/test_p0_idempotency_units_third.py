"""P0 regression tests: write idempotency, incompatible units, third-party numbers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.finance import OrderPayment
from app.models.order import OrderInfo


def _post(client, headers, path, payload, expected=201):
    resp = client.post(f"/api/v1{path}", headers=headers, json=payload)
    assert resp.status_code == expected, resp.get_json()
    return resp.get_json()["data"]


@pytest.fixture()
def trade_env(client, auth_headers):
    entity = _post(client, auth_headers, "/org/entities", {"entity_name": "P0修复主体"})
    shop = _post(
        client,
        auth_headers,
        "/org/shops",
        {"entity_id": entity["id"], "shop_name": "P0修复店", "platform": "1688"},
    )
    warehouse = _post(
        client,
        auth_headers,
        "/org/warehouses",
        {"warehouse_code": "P0WH", "warehouse_name": "P0仓库"},
    )
    supplier = _post(
        client,
        auth_headers,
        "/partners/suppliers",
        {"supplier_code": "P0SUP", "supplier_name": "P0供应商"},
    )
    customer = _post(
        client,
        auth_headers,
        "/partners/customers",
        {"customer_type": 2, "customer_name": "P0客户"},
    )
    product = _post(client, auth_headers, "/products/spus", {"product_name": "P0原料"})
    sku = _post(
        client,
        auth_headers,
        "/products/skus",
        {
            "product_id": product["id"],
            "package_size": "1kg/袋",
            "sku_code": "P0-KG",
            "base_unit": "kg",
        },
    )
    return {
        "entity": entity,
        "shop": shop,
        "warehouse": warehouse,
        "supplier": supplier,
        "customer": customer,
        "product": product,
        "sku": sku,
    }


def _offline_order(client, headers, env, *, key=None, qty="2", price="100.00", paid=False):
    payload = {
        "shop_id": env["shop"]["id"],
        "order_channel": "OFFLINE",
        "customer_id": env["customer"]["id"],
        "paid": paid,
        "items": [{"sku_id": env["sku"]["id"], "quantity": qty, "unit": "kg", "unit_price": price}],
    }
    if key:
        payload["idempotency_key"] = key
    return _post(client, headers, "/orders", payload)


def test_order_explicit_idempotency_key_replays_same_order(client, auth_headers, trade_env):
    first = _offline_order(client, auth_headers, trade_env, key="p0-order-key-001")
    second = _offline_order(client, auth_headers, trade_env, key="p0-order-key-001")

    assert first["id"] == second["id"]
    assert second.get("idempotent_replay") is True

    order_count = db.session.query(OrderInfo).filter(
        OrderInfo.company_id == 1,
        OrderInfo.id == first["id"],
    ).count()
    assert order_count == 1


def test_shipment_and_fefo_deduct_replay_do_not_double_deduct(
    client, auth_headers, trade_env
):
    inbound = _post(
        client,
        auth_headers,
        "/inventory/inbound",
        {
            "warehouse_id": trade_env["warehouse"]["id"],
            "supplier_id": trade_env["supplier"]["id"],
            "sku_id": trade_env["sku"]["id"],
            "batch_no": "P0-BATCH-1",
            "qty": "10",
            "purchase_price": "40.00",
            "idempotency_key": "p0-inbound-ship-001",
        },
    )
    assert Decimal(inbound["stock_qty"]) == Decimal("10.0000")

    order = _offline_order(
        client, auth_headers, trade_env, key="p0-ship-order-001", paid=True
    )
    ship_payload = {
        "order_id": order["id"],
        "warehouse_id": trade_env["warehouse"]["id"],
        "logistics_company": "顺丰速运",
        "shipping_cost": "0.00",
        "idempotency_key": "p0-delivery-key-001",
    }
    first_ship = _post(client, auth_headers, "/fulfillment/deliveries", ship_payload)
    second_ship = _post(client, auth_headers, "/fulfillment/deliveries", ship_payload)

    assert first_ship["id"] == second_ship["id"]
    assert second_ship.get("idempotent_replay") is True

    batch = client.get(
        f"/api/v1/inventory/batches/{inbound['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    assert Decimal(batch["available_qty"]) == Decimal("8.0000")

    deduct_payload = {
        "warehouse_id": trade_env["warehouse"]["id"],
        "sku_id": trade_env["sku"]["id"],
        "qty": "1",
        "ref_type": "SCRAP",
        "remark": "P0 direct deduct",
        "idempotency_key": "p0-fefo-key-001",
    }
    first_deduct = _post(
        client, auth_headers, "/inventory/fefo-deduct", deduct_payload, expected=200
    )
    second_deduct = _post(
        client, auth_headers, "/inventory/fefo-deduct", deduct_payload, expected=200
    )
    assert first_deduct[0]["batch_id"] == second_deduct[0]["batch_id"]
    assert Decimal(str(first_deduct[0]["qty"])) == Decimal("1.0000")

    batch_after_deduct = client.get(
        f"/api/v1/inventory/batches/{inbound['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    assert Decimal(batch_after_deduct["available_qty"]) == Decimal("7.0000")


def test_manual_inbound_same_key_does_not_merge_twice(client, auth_headers, trade_env):
    payload = {
        "warehouse_id": trade_env["warehouse"]["id"],
        "supplier_id": trade_env["supplier"]["id"],
        "sku_id": trade_env["sku"]["id"],
        "batch_no": "P0-INBOUND-REPLAY",
        "qty": "5",
        "purchase_price": "12.00",
        "idempotency_key": "p0-manual-inbound-key-001",
    }
    first = _post(client, auth_headers, "/inventory/inbound", payload)
    second = _post(client, auth_headers, "/inventory/inbound", payload)

    assert first["id"] == second["id"]
    assert second.get("idempotent_replay") is True
    assert Decimal(first["stock_qty"]) == Decimal("5.0000")

    batch = client.get(
        f"/api/v1/inventory/batches/{first['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    assert Decimal(batch["stock_qty"]) == Decimal("5.0000")


def test_same_third_party_no_cannot_be_used_on_two_orders(
    client, auth_headers, trade_env
):
    order1 = _offline_order(client, auth_headers, trade_env, key="p0-tp-order-1")
    order2 = _offline_order(client, auth_headers, trade_env, key="p0-tp-order-2")

    pay_payload_1 = {
        "order_id": order1["id"],
        "pay_amount": "100.00",
        "pay_method": "bank_transfer",
        "third_party_no": "P0-THIRD-UNIQUE-001",
        "idempotency_key": "p0-tp-pay-1",
    }
    pay1 = _post(client, auth_headers, "/orders/payments", pay_payload_1)
    assert pay1["third_party_no"] == "P0-THIRD-UNIQUE-001"

    conflict_resp = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={
            "order_id": order2["id"],
            "pay_amount": "100.00",
            "pay_method": "bank_transfer",
            "third_party_no": "P0-THIRD-UNIQUE-001",
            "idempotency_key": "p0-tp-pay-2",
        },
    )
    assert conflict_resp.status_code == 409
    assert "第三方收款流水号" in conflict_resp.get_json()["message"]

    count = db.session.query(OrderPayment).filter(
        OrderPayment.company_id == 1,
        OrderPayment.third_party_no == "P0-THIRD-UNIQUE-001",
    ).count()
    assert count == 1
