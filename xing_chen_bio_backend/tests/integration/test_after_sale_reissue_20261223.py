"""售后 0 元补发单回归（2026-12-23 老板确认）。

口径：不另建售后单，复用订单 COMP 行 + 现有发货/库存/成本链路；
补发单必须关联原单或退货单，整单只能是 COMP，0 元、不生成收款流水、
不新增客户下单次数；来源单据不存在/客户不一致/退货被驳回时拦截。
"""

from __future__ import annotations

from decimal import Decimal

from app.extensions import db
from app.models.finance import OrderPayment
from app.models.order import OrderItem


def _setup_shipped_order(client, headers, *, stock="100.0000", order_qty="10"):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": "补发主体"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": "补发店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": "RSWH", "warehouse_name": "补发仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": "SUP-RS-1", "supplier_name": "补发供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={"customer_type": 2, "customer_name": "补发客户", "phone": "13800004444"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": "补发原料", "cas_no": "5555-66-7"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "RS-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "B-RS-01",
            "qty": stock,
            "purchase_price": "100.0000",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()

    order = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": True,
            "items": [
                {"sku_id": sku["id"], "quantity": order_qty, "unit": "kg", "unit_price": "200.00"}
            ],
        },
    )
    assert order.status_code in (200, 201), order.get_json()
    order_data = order.get_json()["data"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=headers,
        json={
            "order_id": order_data["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-RS-0001",
            "shipping_cost": "1.00",
        },
    )
    assert ship.status_code == 201, ship.get_json()
    return {"wh": wh, "sku": sku, "cust": cust, "order": order_data}


def _create_return(client, headers, m, qty="2"):
    item_id = m["order"]["items"][0]["id"]
    resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=headers,
        json={
            "order_id": m["order"]["id"],
            "warehouse_id": m["wh"]["id"],
            "return_reason": "含量不达标，协商补发",
            "auto_store": False,
            "items": [
                {"order_item_id": item_id, "return_qty": qty, "return_type": 1}
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _reissue_payload(m, *, qty="2", line_type="COMP", extra=None):
    body = {
        "shop_id": m["order"]["shop_id"],
        "order_channel": "OFFLINE",
        "customer_id": m["cust"]["id"],
        "paid": False,
        "items": [
            {
                "sku_id": m["sku"]["id"],
                "quantity": qty,
                "unit": "kg",
                "line_type": line_type,
                "line_reason": "客诉质量问题补发",
            }
        ],
    }
    if extra:
        body.update(extra)
    return body


def test_reissue_with_return_is_zero_pay_and_linked(client, auth_headers, app):
    m = _setup_shipped_order(client, auth_headers)
    ret = _create_return(client, auth_headers, m)

    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_reissue_payload(
            m,
            extra={
                "source_order_id": m["order"]["id"],
                "source_return_id": ret["id"],
            },
        ),
    )
    assert resp.status_code in (200, 201), resp.get_json()
    data = resp.get_json()["data"]

    assert Decimal(str(data["pay_amount"])) == Decimal("0.00")
    assert data["source_order_id"] == m["order"]["id"]
    assert data["source_return_id"] == ret["id"]
    assert data["items"][0]["line_type"] == "COMP"

    with app.app_context():
        oid = data["id"]
        payments = db.session.query(OrderPayment).filter_by(order_id=oid).count()
        assert payments == 0
        item = db.session.query(OrderItem).filter_by(order_id=oid).one()
        assert item.line_type == "COMP"
        # 补发不是新成交单：订单总数不增加客户下单次数（原单 1 张 + 补发 1 张记录仍在，
        # 但 customer.order_count 不递增）。
        from app.models.partner import Customer

        cust = db.session.query(Customer).filter_by(id=m["cust"]["id"]).one()
        assert int(cust.order_count or 0) == 1


def test_reissue_rejects_normal_line(client, auth_headers):
    m = _setup_shipped_order(client, auth_headers)
    ret = _create_return(client, auth_headers, m)

    body = _reissue_payload(
        m,
        line_type="NORMAL",
        extra={
            "source_order_id": m["order"]["id"],
            "source_return_id": ret["id"],
        },
    )
    # NORMAL 行必须有价；补上价格后仍应因“补发单只能 COMP”被拒
    body["items"][0]["unit_price"] = "200.00"
    resp = client.post("/api/v1/orders", headers=auth_headers, json=body)
    assert resp.status_code == 400, resp.get_json()


def test_reissue_missing_source_returns_404(client, auth_headers):
    m = _setup_shipped_order(client, auth_headers)
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_reissue_payload(m, extra={"source_return_id": 99999999}),
    )
    assert resp.status_code == 404, resp.get_json()


def test_reissue_can_link_only_source_order(client, auth_headers):
    m = _setup_shipped_order(client, auth_headers)
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_reissue_payload(m, qty="1", extra={"source_order_id": m["order"]["id"]}),
    )
    assert resp.status_code in (200, 201), resp.get_json()
    data = resp.get_json()["data"]
    assert data["source_order_id"] == m["order"]["id"]
    assert data["source_return_id"] is None
