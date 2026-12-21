"""Return quantities and inventory movements follow the original shipment batches."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.extensions import db
from app.models.fulfillment import SalesReturnItem
from app.models.inventory import InventoryBatch, InventoryLog


def _get(client, headers, path):
    response = client.get(f"/api/v1{path}", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]


def _create(client, headers, path, payload):
    response = client.post(f"/api/v1{path}", headers=headers, json=payload)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


@pytest.fixture()
def batch_order(client, auth_headers):
    ent = _create(client, auth_headers, "/org/entities", {"entity_name": "批次退货主体"})
    shop = _create(
        client,
        auth_headers,
        "/org/shops",
        {"entity_id": ent["id"], "shop_name": "批次退货店", "platform": "1688"},
    )
    warehouse = _create(
        client,
        auth_headers,
        "/org/warehouses",
        {"warehouse_code": "RETURN", "warehouse_name": "原发货仓"},
    )
    other_warehouse = _create(
        client,
        auth_headers,
        "/org/warehouses",
        {"warehouse_code": "OTHER", "warehouse_name": "另一仓库"},
    )
    supplier = _create(
        client,
        auth_headers,
        "/partners/suppliers",
        {"supplier_code": "SUP-RET-01", "supplier_name": "原料供应商"},
    )
    customer = _create(
        client,
        auth_headers,
        "/partners/customers",
        {"customer_type": 2, "customer_name": "退货客户"},
    )
    product = _create(client, auth_headers, "/products/spus", {"product_name": "批次测试原料"})
    sku = _create(
        client,
        auth_headers,
        "/products/skus",
        {"product_id": product["id"], "package_size": "1kg", "sku_code": "RETURN-1KG"},
    )
    batches = []
    batch_inputs = [("EARLY", "2", 60), ("LATE", "3", 90), ("OTHER", "5", 120)]
    for batch_no, quantity, expiry_days in batch_inputs:
        batch = _create(
            client,
            auth_headers,
            "/inventory/inbound",
            {
                "warehouse_id": warehouse["id"],
                "supplier_id": supplier["id"],
                "sku_id": sku["id"],
                "batch_no": batch_no,
                "qty": quantity,
                "purchase_price": "10.00",
                "expire_date": (date.today() + timedelta(days=expiry_days)).isoformat(),
            },
        )
        batches.append(batch["id"])

    order = _create(
        client,
        auth_headers,
        "/orders",
        {
            "shop_id": shop["id"],
            "customer_id": customer["id"],
            "platform_order_no": "1688-RET-0001",
            "items": [{"sku_id": sku["id"], "quantity": "5", "unit_price": "20.00"}],
        },
    )
    return {
        "order_id": order["id"],
        "item_id": order["items"][0]["id"],
        "warehouse_id": warehouse["id"],
        "other_warehouse_id": other_warehouse["id"],
        "supplier_id": supplier["id"],
        "batch_ids": batches,
    }


@pytest.fixture()
def self_shipment(client, auth_headers, batch_order):
    shipment = _create(
        client,
        auth_headers,
        "/fulfillment/deliveries",
        {
            "order_id": batch_order["order_id"],
            "warehouse_id": batch_order["warehouse_id"],
            "logistics_company": "中通速运",
            "shipping_cost": "15.00",
        },
    )
    shipped_batches = [line["batch_id"] for line in shipment["batch_allocations"]]
    assert shipped_batches == batch_order["batch_ids"][:2]
    return batch_order


def test_return_splits_remaining_quantity_across_original_batches(
    client, auth_headers, self_shipment
):
    order = self_shipment
    early_batch_id, late_batch_id, unrelated_batch_id = order["batch_ids"]
    _create(
        client,
        auth_headers,
        "/fulfillment/returns",
        {
            "order_id": order["order_id"],
            "warehouse_id": order["warehouse_id"],
            "auto_store": True,
            "items": [
                {"order_item_id": order["item_id"], "return_qty": "1", "batch_id": early_batch_id},
            ],
        },
    )
    returned = _create(
        client,
        auth_headers,
        "/fulfillment/returns",
        {
            "order_id": order["order_id"],
            "auto_store": True,
            "items": [{"order_item_id": order["item_id"], "return_qty": "3"}],
        },
    )
    assert {(line["batch_id"], Decimal(line["return_qty"])) for line in returned["items"]} == {
        (early_batch_id, Decimal("1")),
        (late_batch_id, Decimal("2")),
    }
    assert len(returned["items"]) == 2
    assert returned["warehouse_id"] == order["warehouse_id"]
    assert all(line["warehouse_id"] == order["warehouse_id"] for line in returned["items"])

    for batch_id, expected in [(early_batch_id, 2), (late_batch_id, 2), (unrelated_batch_id, 5)]:
        batch = _get(client, auth_headers, f"/inventory/batches/{batch_id}")
        assert Decimal(batch["stock_qty"]) == Decimal(expected)
        assert Decimal(batch["available_qty"]) == Decimal(expected)

    logs = _get(client, auth_headers, "/inventory/logs?type=RETURN")
    assert {
        (log["batch_id"], Decimal(log["change_qty"]))
        for log in logs
        if log["ref_id"] == returned["id"]
    } == {(early_batch_id, Decimal("1")), (late_batch_id, Decimal("2"))}


def test_invalid_return_batch_rolls_back_all_lines(client, auth_headers, self_shipment):
    order = self_shipment
    early_batch_id, _, unrelated_batch_id = order["batch_ids"]
    batch_paths = [f"/inventory/batches/{batch_id}" for batch_id in order["batch_ids"]]
    before = [_get(client, auth_headers, path) for path in batch_paths]
    first_line = {"order_item_id": order["item_id"], "return_qty": "1", "batch_id": early_batch_id}

    invalid_payloads = [
        (order["warehouse_id"], [first_line, {**first_line, "batch_id": unrelated_batch_id}]),
        (order["warehouse_id"], [first_line, {**first_line, "return_qty": "2"}]),
        (order["other_warehouse_id"], [first_line]),
    ]
    for warehouse_id, items in invalid_payloads:
        response = client.post(
            "/api/v1/fulfillment/returns",
            headers=auth_headers,
            json={"order_id": order["order_id"], "warehouse_id": warehouse_id, "items": items},
        )
        assert response.status_code == 400, response.get_json()
        assert [_get(client, auth_headers, path) for path in batch_paths] == before
        returns = _get(client, auth_headers, f"/fulfillment/returns?order_id={order['order_id']}")
        assert returns["items"] == []


def test_explicit_batch_is_reserved_before_auto_allocation(client, auth_headers, self_shipment):
    order = self_shipment
    early_batch_id, late_batch_id, _ = order["batch_ids"]
    returned = _create(
        client,
        auth_headers,
        "/fulfillment/returns",
        {
            "order_id": order["order_id"],
            "items": [
                {"order_item_id": order["item_id"], "return_qty": "2"},
                {"order_item_id": order["item_id"], "return_qty": "2", "batch_id": early_batch_id},
            ],
        },
    )
    assert [(line["batch_id"], Decimal(line["return_qty"])) for line in returned["items"]] == [
        (late_batch_id, Decimal("2")),
        (early_batch_id, Decimal("2")),
    ]


def test_legacy_return_overflow_reserves_remaining_shipment_capacity(
    client, auth_headers, self_shipment
):
    order = self_shipment
    early_batch_id, late_batch_id, _ = order["batch_ids"]
    historical = _create(
        client,
        auth_headers,
        "/fulfillment/returns",
        {
            "order_id": order["order_id"],
            "warehouse_id": order["warehouse_id"],
            "auto_store": True,
            "items": [
                {"order_item_id": order["item_id"], "return_qty": "2", "batch_id": early_batch_id},
            ],
        },
    )

    # Earlier versions could return all four units to the first batch, which shipped only two.
    historical_line = db.session.get(SalesReturnItem, historical["items"][0]["id"])
    historical_line.return_qty = historical_line.actual_qty = Decimal("4")
    old_batch = db.session.get(InventoryBatch, early_batch_id)
    old_batch.stock_qty = old_batch.available_qty = Decimal("4")
    old_log = db.session.scalar(
        select(InventoryLog).where(
            InventoryLog.ref_type == "RETURN", InventoryLog.ref_id == historical["id"]
        )
    )
    old_log.change_qty = old_log.after_qty = Decimal("4")
    db.session.commit()

    returned = _create(
        client,
        auth_headers,
        "/fulfillment/returns",
        {
            "order_id": order["order_id"],
            "auto_store": True,
            "items": [{"order_item_id": order["item_id"], "return_qty": "1"}],
        },
    )
    assert len(returned["items"]) == 1
    assert returned["items"][0]["batch_id"] == late_batch_id
    early_batch = _get(client, auth_headers, f"/inventory/batches/{early_batch_id}")
    late_batch = _get(client, auth_headers, f"/inventory/batches/{late_batch_id}")
    assert Decimal(early_batch["stock_qty"]) == 4
    assert Decimal(late_batch["stock_qty"]) == 1
    original = _get(client, auth_headers, f"/fulfillment/returns/{historical['id']}")
    assert Decimal(original["items"][0]["return_qty"]) == 4


def test_supplier_direct_return_keeps_batch_empty(client, auth_headers, batch_order):
    order = batch_order
    _create(
        client,
        auth_headers,
        "/fulfillment/deliveries",
        {
            "order_id": order["order_id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": order["supplier_id"],
            "logistics_company": "中通快运",
            "shipping_cost": "20.00",
        },
    )
    returned = _create(
        client,
        auth_headers,
        "/fulfillment/returns",
        {
            "order_id": order["order_id"],
            "items": [{"order_item_id": order["item_id"], "return_qty": "2"}],
        },
    )
    assert len(returned["items"]) == 1
    assert returned["items"][0]["batch_id"] is None
    assert Decimal(returned["items"][0]["actual_qty"]) == 0
    assert _get(client, auth_headers, "/inventory/logs?type=RETURN") == []
