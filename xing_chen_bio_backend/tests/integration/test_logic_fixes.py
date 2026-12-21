"""Regression tests for the logic-defect fixes (stock integrity / finance / lifecycle)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.extensions import db


def _today(offset_days: int = 365) -> str:
    return (date.today() + timedelta(days=offset_days)).isoformat()


@pytest.fixture()
def base(client, auth_headers):
    """Shop + warehouse + SPU/SKU + supplier + customer."""
    ent = client.post(
        "/api/v1/org/entities", headers=auth_headers, json={"entity_name": "回归主体"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "回归店", "platform": "1688"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-R01", "warehouse_name": "回归仓"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=auth_headers, json={"product_name": "回归原料"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg", "sku_code": "REG-SKU-01"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-R01", "supplier_name": "回归供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "回归客户",
            "license_name": "回归客户有限公司",
            "credit_code": "91110000MA0000111X",
        },
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "spu": spu, "sku": sku, "sup": sup, "cust": cust}


def _inbound(client, auth_headers, base, qty="100", expire=None, **overrides):
    payload = {
        "warehouse_id": base["wh"]["id"],
        "sku_id": base["sku"]["id"],
        "supplier_id": base["sup"]["id"],
        "qty": qty,
        "purchase_price": "100.00",
        "expire_date": expire or _today(),
    }
    payload.update(overrides)
    return client.post("/api/v1/inventory/inbound", headers=auth_headers, json=payload)


def _create_order(
    client, auth_headers, base, *, qty="2", price="100.00", paid=True, channel="ONLINE"
):
    return client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": base["shop"]["id"],
            "customer_id": base["cust"]["id"],
            "platform_order_no": f"REG-{date.today():%Y%m%d}-{qty}-{paid}-{channel}",
            "order_channel": channel,
            "paid": paid,
            "items": [{"sku_id": base["sku"]["id"], "quantity": qty, "unit_price": price}],
        },
    )


# --- 库存：入库校验 / 过期 / 报废 ------------------------------------------------


def test_inbound_rejects_unknown_warehouse_and_sku(client, auth_headers, base):
    resp = _inbound(client, auth_headers, base, warehouse_id=99999)
    assert resp.status_code == 404
    resp = _inbound(client, auth_headers, base, sku_id=88888)
    assert resp.status_code == 404
    resp = _inbound(client, auth_headers, base, supplier_id=77777)
    assert resp.status_code == 404
    # 合法入库仍然可用
    assert _inbound(client, auth_headers, base).status_code == 201


def test_inbound_rejects_expired_batch(client, auth_headers, base):
    resp = _inbound(
        client, auth_headers, base, expire=(date.today() - timedelta(days=1)).isoformat()
    )
    assert resp.status_code == 400
    assert "过期" in resp.get_json()["message"]


def test_inbound_rejects_expire_before_production(client, auth_headers, base):
    resp = _inbound(
        client,
        auth_headers,
        base,
        production_date=_today(10),
        expire=_today(5),
    )
    assert resp.status_code == 400


def test_scrap_releases_expired_and_quarantined_stock(client, auth_headers, base):
    batch = _inbound(client, auth_headers, base, qty="10").get_json()["data"]

    resp = client.post(
        "/api/v1/inventory/scrap",
        headers=auth_headers,
        json={"batch_id": batch["id"], "qty": "4", "reason": "过期报废"},
    )
    assert resp.status_code == 200
    assert resp.get_json()["data"]["stock_qty"] == "6.0000"

    over = client.post(
        "/api/v1/inventory/scrap",
        headers=auth_headers,
        json={"batch_id": batch["id"], "qty": "99"},
    )
    assert over.status_code == 409


# --- 订单：SKU 校验 / 挂账 / 部分发货 / 完结 ------------------------------------


def test_order_rejects_unknown_sku(client, auth_headers, base):
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": base["shop"]["id"],
            "customer_id": base["cust"]["id"],
            "platform_order_no": "REG-UNKNOWN-SKU",
            "items": [{"sku_id": 424242, "quantity": "1", "unit_price": "1.00"}],
        },
    )
    assert resp.status_code == 404


def test_order_paid_flag_controls_payment_record(client, auth_headers, base):
    paid = _create_order(client, auth_headers, base, paid=True, channel="OFFLINE").get_json()[
        "data"
    ]
    assert paid["pay_status"] == 1
    payments = client.get(
        f"/api/v1/orders/payments?order_id={paid['id']}", headers=auth_headers
    ).get_json()["data"]["items"]
    assert sum(float(p["pay_amount"]) for p in payments) == 200.0

    unpaid = _create_order(
        client, auth_headers, base, paid=False, channel="OFFLINE", price="300.00"
    ).get_json()["data"]
    assert unpaid["pay_status"] == 0
    payments = client.get(
        f"/api/v1/orders/payments?order_id={unpaid['id']}", headers=auth_headers
    ).get_json()["data"]["items"]
    assert payments == []


def test_partial_shipment_can_be_finished(client, auth_headers, base):
    _inbound(client, auth_headers, base, qty="100")
    order = _create_order(client, auth_headers, base, qty="5").get_json()["data"]
    item_id = order["items"][0]["id"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": base["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": item_id, "quantity": "2"}],
        },
    )
    assert ship.status_code == 201
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["order_status"] == "PARTIAL_DELIVERED"

    # 取消应被拒绝，但可以走完结，避免订单永久卡死
    assert client.delete(f"/api/v1/orders/{order['id']}", headers=auth_headers).status_code in (
        400,
        409,
    )
    done = client.patch(f"/api/v1/orders/{order['id']}/finish", headers=auth_headers)
    assert done.status_code == 200
    assert done.get_json()["data"]["order_status"] == "FINISHED"


def test_return_requires_shipped_quantity(client, auth_headers, base):
    _inbound(client, auth_headers, base, qty="100")
    order = _create_order(client, auth_headers, base, qty="4").get_json()["data"]
    item_id = order["items"][0]["id"]

    # 未发货：退货退款(return_type=1)被拒，但仅退款(return_type=2)允许按订单量申请
    resp_physical = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": item_id, "return_qty": "1", "return_type": 1}],
        },
    )
    assert resp_physical.status_code == 400

    resp_refund_only = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": item_id, "return_qty": "1", "return_type": 2}],
        },
    )
    assert resp_refund_only.status_code == 201

    # 发 2 件后：订单4件中未发部分已仅退款1件（不挤占已发2件），实物退货上限=min(已发2, 订单剩3)=2件
    # 超过已发量(退3件)必须被拒；退2件成功后再退1件被拒
    client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": base["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": item_id, "quantity": "2"}],
        },
    )
    too_many = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": item_id, "return_qty": "3", "return_type": 1}],
        },
    )
    assert too_many.status_code == 400
    ok_resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": item_id, "return_qty": "2", "return_type": 1}],
        },
    )
    assert ok_resp.status_code == 201
    over_after = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": item_id, "return_qty": "1", "return_type": 1}],
        },
    )
    assert over_after.status_code == 400


# --- 财务：退款受实收约束 ------------------------------------------------------


def test_refund_cannot_exceed_received(client, auth_headers, base):
    order = _create_order(
        client, auth_headers, base, qty="2", price="100.00", paid=False, channel="OFFLINE"
    ).get_json()["data"]

    resp = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "150.00"},
    )
    assert resp.status_code == 400
    assert "实收" in resp.get_json()["message"]

    client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "200.00"},
    )
    assert (
        client.post(
            "/api/v1/orders/refunds",
            headers=auth_headers,
            json={"order_id": order["id"], "refund_amount": "200.00"},
        ).status_code
        == 201
    )

    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["pay_status"] == 0  # 全额退款后不再显示已付款


# --- 打样：出库与撤销回库 ------------------------------------------------------


def test_sample_ship_deducts_and_cancel_restores(client, auth_headers, base):
    _inbound(client, auth_headers, base, qty="10")
    summary_before = client.get("/api/v1/inventory/summary", headers=auth_headers).get_json()[
        "data"
    ]
    before_qty = float(
        next(r["available_qty"] for r in summary_before if r["sku_id"] == base["sku"]["id"])
    )

    sample = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": base["shop"]["id"],
            "customer_id": base["cust"]["id"],
            "warehouse_id": base["wh"]["id"],
            "items": [{"sku_id": base["sku"]["id"], "quantity": "3"}],
        },
    ).get_json()["data"]

    shipped = client.patch(
        f"/api/v1/fulfillment/samples/{sample['id']}/status",
        headers=auth_headers,
        json={"status": "SHIPPED", "tracking_no": "SF-REG-1"},
    )
    assert shipped.status_code == 200
    summary_after = client.get("/api/v1/inventory/summary", headers=auth_headers).get_json()["data"]
    after_qty = float(
        next(r["available_qty"] for r in summary_after if r["sku_id"] == base["sku"]["id"])
    )
    assert after_qty == before_qty - 3

    cancelled = client.patch(
        f"/api/v1/fulfillment/samples/{sample['id']}/status",
        headers=auth_headers,
        json={"status": "CANCELLED"},
    )
    assert cancelled.status_code == 200
    summary_final = client.get("/api/v1/inventory/summary", headers=auth_headers).get_json()["data"]
    final_qty = float(
        next(r["available_qty"] for r in summary_final if r["sku_id"] == base["sku"]["id"])
    )
    assert final_qty == before_qty


def test_sample_ship_requires_warehouse(client, auth_headers, base):
    sample = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": base["shop"]["id"],
            "customer_id": base["cust"]["id"],
            "items": [{"sku_id": base["sku"]["id"], "quantity": "1"}],
        },
    ).get_json()["data"]
    resp = client.patch(
        f"/api/v1/fulfillment/samples/{sample['id']}/status",
        headers=auth_headers,
        json={"status": "SHIPPED"},
    )
    assert resp.status_code == 400


# --- 主数据删除约束 ------------------------------------------------------------


def test_cannot_delete_warehouse_or_sku_with_stock(client, auth_headers, base):
    _inbound(client, auth_headers, base, qty="5")
    assert (
        client.delete(
            f"/api/v1/org/warehouses/{base['wh']['id']}", headers=auth_headers
        ).status_code
        == 400
    )
    assert (
        client.delete(
            f"/api/v1/products/skus/{base['sku']['id']}", headers=auth_headers
        ).status_code
        == 400
    )
    assert (
        client.delete(
            f"/api/v1/products/spus/{base['spu']['id']}", headers=auth_headers
        ).status_code
        == 400
    )


def test_cannot_delete_customer_with_open_order(client, auth_headers, base):
    _create_order(client, auth_headers, base, paid=False, channel="OFFLINE")
    resp = client.delete(f"/api/v1/partners/customers/{base['cust']['id']}", headers=auth_headers)
    assert resp.status_code == 400


# --- 采购：运费摊入批次成本 ----------------------------------------------------


def test_purchase_freight_is_allocated_to_batch_cost(client, auth_headers, base):
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": base["sup"]["id"],
            "warehouse_id": base["wh"]["id"],
            "shipping_fee": "100.00",
            "items": [
                {"sku_id": base["sku"]["id"], "quantity": "10", "unit_price": "100.00"},
            ],
        },
    ).get_json()["data"]
    detail = client.get(f"/api/v1/purchases/{po['id']}", headers=auth_headers).get_json()["data"]
    rec = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-FREIGHT-01",
            "items": [
                {
                    "purchase_item_id": detail["items"][0]["id"],
                    "inbound_qty": "10",
                    "goods_name": "回归原料",
                    "spec": "1kg",
                    "weight": "10",
                    "expire_date": _today(),
                }
            ],
        },
    )
    assert rec.status_code == 200
    batch = rec.get_json()["data"]["received_batches"][0]
    # 100 运费 / 1000 货款 = 10%，单价 100 -> 成本 110
    assert float(batch["purchase_price"]) == pytest.approx(110.0, rel=1e-6)


# --- 报表：未发货订单也应有成本 ------------------------------------------------


def test_dashboard_cogs_covers_unshipped_orders(client, auth_headers, base):
    _inbound(client, auth_headers, base, qty="10")
    _create_order(client, auth_headers, base, qty="2", price="200.00", paid=True, channel="OFFLINE")
    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert float(dash["cogs"]) == pytest.approx(200.0, rel=1e-6)  # 2 * 100 成本快照
    assert float(dash["gross_profit"]) == pytest.approx(200.0, rel=1e-6)


# --- 权限：兜底拒绝 ------------------------------------------------------------


def test_data_scope_filter_fails_closed(app):
    from types import SimpleNamespace

    from sqlalchemy import select

    from app.models.order import OrderInfo
    from app.services.auth_service import AuthService

    with app.app_context():
        ctx = SimpleNamespace(
            is_super_admin=False, data_scope="SHOP", shop_ids=[1], employee_id=None
        )
        stmt = AuthService.apply_data_scope_filter(select(OrderInfo), ctx=ctx, shop_col=None)
        assert db.session.execute(stmt).all() == []
