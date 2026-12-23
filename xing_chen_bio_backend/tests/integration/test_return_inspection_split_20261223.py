"""收货质检按数量拆分处置回归（2026-12-23）。

口径：质量退货先申请、仓管签收，质检入库时才判定良品/隔离/报废；
同一退货行可按数量拆分（10kg = 6 良品 + 4 次品隔离），并写处置台账。
"""

from __future__ import annotations

from decimal import Decimal

from app.extensions import db
from app.models.fulfillment import SalesReturnDisposition
from app.models.inventory import InventoryBatch


def _setup_shipped_order(client, auth_headers, *, stock="100.0000", order_qty="10"):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "质检退货主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "质检退货店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "QCWH", "warehouse_name": "质检退货仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-QC-1", "supplier_name": "质检供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "质检客户", "phone": "13800003333"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "质检原料", "cas_no": "3333-44-5"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "QC-KG-01",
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
            "batch_no": "B-QC-01",
            "qty": stock,
            "purchase_price": "100.0000",
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": False,
            "items": [
                {
                    "sku_id": sku["id"],
                    "quantity": order_qty,
                    "unit": "kg",
                    "unit_price": "200.0000",
                }
            ],
        },
    )
    assert order.status_code in (200, 201), order.get_json()
    order_data = order.get_json()["data"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order_data["id"],
            "warehouse_id": wh["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-QC-0001",
            "shipping_cost": "1.00",
        },
    )
    assert ship.status_code == 201, ship.get_json()
    return {"wh": wh, "sku": sku, "order": order_data}


def _create_return(client, headers, m, qty="10"):
    item_id = m["order"]["items"][0]["id"]
    resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=headers,
        json={
            "order_id": m["order"]["id"],
            "warehouse_id": m["wh"]["id"],
            "return_reason": "客户反馈部分结块",
            "auto_store": False,
            "items": [
                {
                    "order_item_id": item_id,
                    "return_qty": qty,
                    "return_type": 1,
                }
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()["data"]
    assert data["status"] == "APPLY"
    return data


def _batches(app, wh_id, sku_id):
    with app.app_context():
        rows = (
            db.session.query(
                InventoryBatch.batch_no,
                InventoryBatch.available_qty,
                InventoryBatch.locked_qty,
                InventoryBatch.stock_qty,
            )
            .filter(
                InventoryBatch.warehouse_id == wh_id,
                InventoryBatch.sku_id == sku_id,
            )
            .all()
        )
        return {
            no: {
                "available": Decimal(str(avail)),
                "locked": Decimal(str(locked)),
                "stock": Decimal(str(stock)),
            }
            for no, avail, locked, stock in rows
        }


def test_split_good_and_defect_on_inspection(client, auth_headers, app):
    m = _setup_shipped_order(client, auth_headers)
    ret = _create_return(client, auth_headers, m)
    sri_id = ret["items"][0]["id"]

    recv = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={"status": "RECEIVED"},
    )
    assert recv.status_code == 200, recv.get_json()

    stored = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={
            "status": "STORED",
            "dispositions": [
                {"return_item_id": sri_id, "quantity": "6", "quality_status": 1},
                {
                    "return_item_id": sri_id,
                    "quantity": "4",
                    "quality_status": 2,
                    "remark": "结块隔离",
                },
            ],
        },
    )
    assert stored.status_code == 200, stored.get_json()
    body = stored.get_json()["data"]
    assert body["status"] == "STORED"
    assert len(body.get("dispositions", [])) == 2

    batches = _batches(app, m["wh"]["id"], m["sku"]["id"])
    # 发货后原批次 90；6kg 良品回库 -> 96 可售
    assert batches["B-QC-01"]["available"] == Decimal("96.0000")
    # 4kg 次品进入隔离批次：锁定不可售，不进 available
    defect_key = next(k for k in batches if k.endswith("-DEFECT"))
    assert batches[defect_key]["locked"] == Decimal("4.0000")
    assert batches[defect_key]["available"] == Decimal("0.0000")

    with app.app_context():
        disp = (
            db.session.query(SalesReturnDisposition)
            .filter_by(return_id=ret["id"])
            .order_by(SalesReturnDisposition.id)
            .all()
        )
        assert [int(d.quality_status) for d in disp] == [1, 2]
        assert [d.order_qty for d in disp] == [Decimal("6.0000"), Decimal("4.0000")]
        assert all(d.stock_qty > 0 for d in disp)


def test_disposition_qty_mismatch_rejected_and_no_stock_change(
    client, auth_headers, app
):
    m = _setup_shipped_order(client, auth_headers)
    ret = _create_return(client, auth_headers, m)
    sri_id = ret["items"][0]["id"]

    client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={"status": "RECEIVED"},
    )
    before = _batches(app, m["wh"]["id"], m["sku"]["id"])

    bad = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={
            "status": "STORED",
            "dispositions": [
                {"return_item_id": sri_id, "quantity": "9", "quality_status": 1},
                {"return_item_id": sri_id, "quantity": "2", "quality_status": 3},
            ],
        },
    )
    assert bad.status_code == 400, bad.get_json()

    # 事务回滚：库存与退货状态均未变，也没有处置台账
    after = _batches(app, m["wh"]["id"], m["sku"]["id"])
    assert before == after
    with app.app_context():
        assert (
            db.session.query(SalesReturnDisposition)
            .filter_by(return_id=ret["id"])
            .count()
            == 0
        )
