"""第二轮审计修复回归：财务流水保护、取消前退款、退货足额退款关单。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest


@pytest.fixture()
def master(client, auth_headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "二轮审计主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "二轮审计店", "platform": "1688"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-AUD2", "warehouse_name": "二轮审计仓"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=auth_headers, json={"product_name": "二轮审计原料"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": "AUD2-SKU-1",
            "package_size": "1kg",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-AUD2", "supplier_name": "二轮供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "二轮客户"},
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "sku": sku, "sup": sup, "cust": cust}


def _inbound(client, headers, m, qty="20"):
    expire = (date.today() + timedelta(days=365)).isoformat()
    return client.post(
        "/api/v1/inventory/inbound",
        headers=headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "qty": qty,
            "purchase_price": "100.00",
            "expire_date": expire,
        },
    )


def _order(client, headers, m, *, no: str, qty="2", price="100.00", paid=True):
    return client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust"]["id"],
            "platform_order_no": no,
            "order_channel": "ONLINE",
            "paid": paid,
            "items": [{"sku_id": m["sku"]["id"], "quantity": qty, "unit_price": price}],
        },
    )


def test_paid_order_cannot_be_deleted_even_with_auto_payment(client, auth_headers, master):
    """下单自动收款也是财务流水，删除订单必须被拦截。"""
    order = _order(client, auth_headers, master, no="AUD2-DEL-1").get_json()["data"]
    resp = client.delete(f"/api/v1/orders/{order['id']}", headers=auth_headers)
    assert resp.status_code == 400
    assert "收款" in resp.get_json()["message"]


def test_cancel_paid_order_requires_refund_then_allows(client, auth_headers, master):
    """净收款 > 0 的订单不能直接取消；全额退款后净收款为 0，允许取消。"""
    order = _order(client, auth_headers, master, no="AUD2-CAN-1").get_json()["data"]

    blocked = client.patch(f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers)
    assert blocked.status_code == 400
    assert "退款" in blocked.get_json()["message"]

    refund = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "200.00", "refund_method": "BANK"},
    )
    assert refund.status_code == 201

    cancelled = client.patch(f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers)
    assert cancelled.status_code == 200
    assert cancelled.get_json()["data"]["order_status"] == "CANCELLED"


def test_return_cannot_close_refunded_before_full_amount(client, auth_headers, master):
    """只退一部分时，手动把退货单置为 REFUNDED 必须被拦截；足额退款后自动关闭。"""
    _inbound(client, auth_headers, master)
    order = _order(client, auth_headers, master, no="AUD2-RET-1").get_json()["data"]
    item_id = order["items"][0]["id"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": master["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": item_id, "quantity": "2"}],
        },
    )
    assert ship.status_code == 201

    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": master["wh"]["id"],
            "items": [
                {"order_item_id": item_id, "return_qty": "1", "return_type": 1, "quality_status": 1}
            ],
        },
    )
    assert ret.status_code == 201
    return_id = ret.get_json()["data"]["id"]
    assert ret.get_json()["data"]["status"] == "APPLY"
    # 仓库质检确认入库后转为 STORED
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{return_id}/status",
            headers=auth_headers,
            json={"status": "STORED"},
        ).status_code
        == 200
    )

    partial = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "return_id": return_id,
            "refund_amount": "50.00",
        },
    )
    assert partial.status_code == 201

    close_early = client.patch(
        f"/api/v1/fulfillment/returns/{return_id}/status",
        headers=auth_headers,
        json={"status": "REFUNDED"},
    )
    assert close_early.status_code == 400
    assert "足额" in close_early.get_json()["message"]

    final_refund = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "return_id": return_id,
            "refund_amount": "50.00",
            "idempotency_key": "ret-final-refund-50",
        },
    )
    assert final_refund.status_code == 201

    detail = client.get(
        f"/api/v1/fulfillment/returns/{return_id}", headers=auth_headers
    ).get_json()["data"]
    assert detail["status"] == "REFUNDED"
