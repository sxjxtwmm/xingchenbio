"""P2-3 随货赠品/样品/赔偿行（order_item.line_type）回归（2026-12-22）。

业务口径：
- 成交单随货搭赠不再另开样品单，而是同一订单内的 GIFT/SAMPLE/COMP 行；
- 非普通行 0 元、不计应收，但数量照常扣库存、成本快照照记；
- 必须填写原因；本期不设金额阈值、不阻断，全部写入创建审计 free_line_items；
- 非普通行不进入“低于成本”放行列表。
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.extensions import db
from app.models.auth import AuditLog
from app.schemas.order import OrderCreateSchema


def _setup_basic(client, auth_headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "赠品测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "赠品测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "GIFTWH", "warehouse_name": "赠品测试仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-GIFT-1", "supplier_name": "赠品供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "赠品客户",
            "phone": "13800001111",
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "赠品测试原料", "cas_no": "0000-00-0"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "GIFT-KG-01",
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
            "batch_no": "B-GIFT-01",
            "qty": "10.0000",
            "purchase_price": "100.0000",
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()

    return {"shop": shop, "wh": wh, "cust": cust, "sku": sku}


def _gift_order_payload(m, **item_overrides):
    normal = {
        "sku_id": m["sku"]["id"],
        "quantity": "1",
        "unit": "kg",
        "unit_price": "200.0000",
    }
    gift = {
        "sku_id": m["sku"]["id"],
        "quantity": "0.1",
        "unit": "kg",
        "line_type": "GIFT",
        "line_reason": "随单赠 100g 小样",
    }
    gift.update(item_overrides)
    return {
        "shop_id": m["shop"]["id"],
        "order_channel": "OFFLINE",
        "customer_id": m["cust"]["id"],
        "paid": True,
        "items": [normal, gift],
    }


def test_gift_line_zero_amount_persisted_and_returned(client, auth_headers):
    m = _setup_basic(client, auth_headers)

    resp = client.post(
        "/api/v1/orders", headers=auth_headers, json=_gift_order_payload(m)
    )
    assert resp.status_code in (200, 201), resp.get_json()
    order = resp.get_json()["data"]

    # 赠品不计应收：订单金额只有正常行 1kg * 200
    assert Decimal(str(order["pay_amount"])) == Decimal("200.00")

    by_type = {i["line_type"]: i for i in order["items"]}
    assert "NORMAL" in by_type and "GIFT" in by_type
    gift = by_type["GIFT"]
    assert Decimal(str(gift["unit_price"])) == Decimal("0.0000")
    assert Decimal(str(gift["total_price"])) == Decimal("0.00")
    assert gift["line_reason"] == "随单赠 100g 小样"
    # 成本快照仍按采购成本冻结（100/kg），用于赠品成本归集
    assert Decimal(str(gift["cost_price_snapshot"])) == Decimal("100.0000")

    # 详情接口同样返回
    detail = client.get(
        f"/api/v1/orders/{order['id']}", headers=auth_headers
    ).get_json()["data"]
    detail_gift = [i for i in detail["items"] if i["line_type"] == "GIFT"][0]
    assert detail_gift["line_reason"] == "随单赠 100g 小样"


def test_gift_sample_comp_all_audited_and_not_below_cost(app, client, auth_headers):
    m = _setup_basic(client, auth_headers)
    payload = _gift_order_payload(m)
    # 追加随单样品与赔偿行
    payload["items"].extend(
        [
            {
                "sku_id": m["sku"]["id"],
                "quantity": "0.05",
                "unit": "kg",
                "line_type": "SAMPLE",
                "line_reason": "随货样品 50g",
            },
            {
                "sku_id": m["sku"]["id"],
                "quantity": "0.02",
                "unit": "kg",
                "line_type": "COMP",
                "line_reason": "上次破损补发",
            },
        ]
    )

    resp = client.post("/api/v1/orders", headers=auth_headers, json=payload)
    assert resp.status_code in (200, 201), resp.get_json()
    order_id = resp.get_json()["data"]["id"]

    with app.app_context():
        log = (
            db.session.query(AuditLog)
            .filter_by(module="order", action="create", biz_id=str(order_id))
            .first()
        )
        assert log is not None
        detail = json.loads(log.detail_json)

        free_items = detail.get("free_line_items") or []
        assert len(free_items) == 3
        assert {x["line_type"] for x in free_items} == {"GIFT", "SAMPLE", "COMP"}
        assert all(x["reason"] for x in free_items)

        # 赠品 0 元是预期让利，不应进入“低于成本放行”列表
        assert not detail.get("below_cost_items")

        gift_audit = next(x for x in free_items if x["line_type"] == "GIFT")
        # 单位成本 100/kg；0.1kg 本行赠品成本金额 = 10.00
        assert Decimal(gift_audit["unit_cost"]) == Decimal("100.0000")
        assert Decimal(gift_audit["cost_amount"]) == Decimal("10.00")


def test_gift_without_reason_rejected():
    payload = _schema_payload(
        {"sku_id": 1, "quantity": "1", "line_type": "GIFT"}  # 缺 reason
    )
    with pytest.raises(ValidationError):
        OrderCreateSchema(**payload)


@pytest.mark.parametrize(
    "bad_item",
    [
        {"line_type": "GIFT", "line_reason": "x", "unit_price": "5.00"},
        {"line_type": "COMP", "line_reason": "x", "markup_amount": "10.00"},
        {"line_type": "SAMPLE", "line_reason": "x", "unit_price": "0", "markup_amount": "1"},
    ],
)
def test_free_line_rejects_positive_price_or_markup(bad_item):
    item = {"sku_id": 1, "quantity": "1", "unit": "kg"}
    item.update(bad_item)
    with pytest.raises(ValidationError):
        OrderCreateSchema(**_schema_payload(item))


def test_normal_line_still_requires_price():
    item = {"sku_id": 1, "quantity": "1", "unit": "kg"}  # 无单价也无加价
    with pytest.raises(ValidationError):
        OrderCreateSchema(**_schema_payload(item))


def _schema_payload(item):
    return {
        "shop_id": 1,
        "customer_id": 1,
        "items": [item],
    }


def test_delivery_detail_marks_gift_lines(client, auth_headers):
    """发货/拣货明细通过 order_item 关联返回赠品标识，摘要带【赠】前缀。"""
    m = _setup_basic(client, auth_headers)
    resp = client.post(
        "/api/v1/orders", headers=auth_headers, json=_gift_order_payload(m)
    )
    assert resp.status_code in (200, 201), resp.get_json()
    order = resp.get_json()["data"]
    normal_id = next(i["id"] for i in order["items"] if i["line_type"] == "NORMAL")
    gift_id = next(i["id"] for i in order["items"] if i["line_type"] == "GIFT")

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-GIFT-01",
            "shipping_cost": "0.00",
            "items": [
                {"order_item_id": normal_id, "quantity": "1"},
                {"order_item_id": gift_id, "quantity": "0.1"},
            ],
        },
    )
    assert ship.status_code == 201, ship.get_json()
    delivery = ship.get_json()["data"]

    by_oi = {i["order_item_id"]: i for i in delivery["items"]}
    assert by_oi[gift_id]["line_type"] == "GIFT"
    assert by_oi[gift_id]["is_gift_line"] is True
    assert by_oi[gift_id]["line_reason"] == "随单赠 100g 小样"
    assert by_oi[normal_id]["line_type"] == "NORMAL"
    assert by_oi[normal_id]["is_gift_line"] is False
    assert "【赠】" in delivery["items_summary"]

    # 发货详情 GET 同样带标识
    detail = client.get(
        f"/api/v1/fulfillment/deliveries/{delivery['id']}", headers=auth_headers
    )
    assert detail.status_code == 200
    d_items = detail.get_json()["data"]["items"]
    assert any(i["order_item_id"] == gift_id and i["line_type"] == "GIFT" for i in d_items)


def test_gift_summary_report_totals_and_filter(client, auth_headers):
    m = _setup_basic(client, auth_headers)
    payload = _gift_order_payload(m)
    payload["items"].extend(
        [
            {
                "sku_id": m["sku"]["id"],
                "quantity": "0.05",
                "unit": "kg",
                "line_type": "SAMPLE",
                "line_reason": "随货样品 50g",
            },
            {
                "sku_id": m["sku"]["id"],
                "quantity": "0.02",
                "unit": "kg",
                "line_type": "COMP",
                "line_reason": "破损补发",
            },
        ]
    )
    resp = client.post("/api/v1/orders", headers=auth_headers, json=payload)
    assert resp.status_code in (200, 201), resp.get_json()

    r = client.get("/api/v1/reports/gift-summary", headers=auth_headers)
    assert r.status_code == 200, r.get_json()
    data = r.get_json()["data"]

    # 0.1*100 + 0.05*100 + 0.02*100 = 17.00
    assert Decimal(data["summary"]["total_cost"]) == Decimal("17.00")
    assert data["summary"]["line_count"] == 3
    types = {x["line_type"]: x for x in data["summary"]["by_type"]}
    assert set(types) == {"GIFT", "SAMPLE", "COMP"}
    assert Decimal(types["GIFT"]["cost_amount"]) == Decimal("10.00")
    assert types["GIFT"]["line_count"] == 1

    # 按类型筛选
    r2 = client.get(
        "/api/v1/reports/gift-summary?line_type=SAMPLE", headers=auth_headers
    )
    d2 = r2.get_json()["data"]
    assert d2["summary"]["line_count"] == 1
    assert d2["items"][0]["line_type"] == "SAMPLE"
    assert d2["items"][0]["line_type_label"] == "随单样品"

    # 按客户筛选（不存在的客户 -> 空）
    r3 = client.get(
        "/api/v1/reports/gift-summary?customer_id=999999", headers=auth_headers
    )
    assert r3.get_json()["data"]["summary"]["line_count"] == 0

    # 非法类型 422
    r4 = client.get("/api/v1/reports/gift-summary?line_type=HACK", headers=auth_headers)
    assert r4.status_code == 422


def test_gift_summary_export_excel(client, auth_headers):
    m = _setup_basic(client, auth_headers)
    resp = client.post(
        "/api/v1/orders", headers=auth_headers, json=_gift_order_payload(m)
    )
    assert resp.status_code in (200, 201)

    r = client.get("/api/v1/reports/gift-summary/export", headers=auth_headers)
    assert r.status_code == 200
    assert r.data[:2] == b"PK"  # xlsx (zip) magic bytes
    assert "spreadsheetml" in r.mimetype
