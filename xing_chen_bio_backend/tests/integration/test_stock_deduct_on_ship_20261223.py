"""库存扣减时点口径回归（2026-12-23 老板拍板）。

口径：
- 下单不锁库存、不预占、不扣减（是否需要下单锁库存运行一段时间后再定）；
- 库存只在实际发货时按本次实发商品/数量扣减（FEFO），代发不扣本地仓；
- 未发货订单取消不做库存回补（因为下单时根本没扣）；
- 已发货订单不能直接取消，须走退货入库流程。
"""

from __future__ import annotations

from decimal import Decimal

from app.core.constants import InventoryRefType
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryLog


def _setup_stock(client, auth_headers, *, qty: str = "100.0000"):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "库存时点测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "库存时点测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "SHIPWH", "warehouse_name": "发货扣减测试仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-SHIP-1", "supplier_name": "发货扣减供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "发货扣减客户", "phone": "13800002222"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "发货扣减原料", "cas_no": "2222-33-4"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "SHIP-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "B-SHIP-01",
            "qty": qty,
            "purchase_price": "100.0000",
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()
    return {"shop": shop, "wh": wh, "cust": cust, "sku": sku}


def _batch_qty(app, wh_id: int, sku_id: int) -> tuple[Decimal, Decimal]:
    with app.app_context():
        rows = db.session.query(
            InventoryBatch.available_qty, InventoryBatch.locked_qty
        ).filter(
            InventoryBatch.warehouse_id == wh_id,
            InventoryBatch.sku_id == sku_id,
        ).all()
        return (
            sum((Decimal(r[0]) for r in rows), Decimal("0")),
            sum((Decimal(r[1]) for r in rows), Decimal("0")),
        )


def _order_out_log_count(app, order_id: int) -> int:
    with app.app_context():
        return (
            db.session.query(InventoryLog)
            .filter(
                InventoryLog.ref_type == InventoryRefType.ORDER.value,
                InventoryLog.ref_id == order_id,
                InventoryLog.type == "OUT",
            )
            .count()
        )


def _create_unpaid_order(client, auth_headers, m, qty: str = "10"):
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": qty,
                    "unit": "kg",
                    "unit_price": "200.0000",
                }
            ],
        },
    )
    assert resp.status_code in (200, 201), resp.get_json()
    return resp.get_json()["data"]


def test_order_creation_and_cancel_do_not_touch_stock(client, auth_headers, app):
    m = _setup_stock(client, auth_headers)
    assert _batch_qty(app, m["wh"]["id"], m["sku"]["id"]) == (
        Decimal("100.0000"),
        Decimal("0.0000"),
    )

    order = _create_unpaid_order(client, auth_headers, m, "10")

    # 下单不扣减、不预占：可用量与锁定量都不变，也没有出库流水
    assert _batch_qty(app, m["wh"]["id"], m["sku"]["id"]) == (
        Decimal("100.0000"),
        Decimal("0.0000"),
    )
    assert _order_out_log_count(app, order["id"]) == 0

    # 未发货订单取消：因为从未扣库存，取消也不应产生任何回补/出库动作
    cancel = client.patch(f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers)
    assert cancel.status_code == 200, cancel.get_json()

    assert _batch_qty(app, m["wh"]["id"], m["sku"]["id"]) == (
        Decimal("100.0000"),
        Decimal("0.0000"),
    )
    assert _order_out_log_count(app, order["id"]) == 0


def test_stock_deducted_when_actually_shipped(client, auth_headers, app):
    m = _setup_stock(client, auth_headers)
    order = _create_unpaid_order(client, auth_headers, m, "10")

    assert _batch_qty(app, m["wh"]["id"], m["sku"]["id"])[0] == Decimal("100.0000")

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-STOCK-0001",
            "shipping_cost": "1.00",
        },
    )
    assert ship.status_code == 201, ship.get_json()
    data = ship.get_json()["data"]

    # 按本次实发 10kg 扣减，FEFO 分配到批次并写出库流水
    assert _batch_qty(app, m["wh"]["id"], m["sku"]["id"])[0] == Decimal("90.0000")
    assert _order_out_log_count(app, order["id"]) >= 1
    assert sum(Decimal(str(a["quantity"])) for a in data["batch_allocations"]) == Decimal(
        "10.0000"
    )
