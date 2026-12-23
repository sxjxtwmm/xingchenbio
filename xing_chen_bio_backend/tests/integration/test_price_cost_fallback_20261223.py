"""P2-3 定价兜底校验回归（2026-12-23）。

口径：
- 按“成本 + 加价”自动定价时，若批次/报价/历史采购均无成本且未填 manual_cost_price，
  系统不得把加价（含负加价）加在 0 成本上生成错误售价，必须拦截并提示补成本；
  （负 markup 本身是合法的降价录入，有成本时走既有低价风控，不在此重复禁止。）
- 直接指定成交单价的订单不因缺成本被阻断，但写入创建审计 missing_cost_items；
- 赠品/样品/赔偿 0 元行不进入缺成本提示。
"""

from __future__ import annotations

import json
from decimal import Decimal

from app.extensions import db
from app.models.auth import AuditLog


def _setup_no_cost(client, auth_headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "定价兜底测试主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "定价兜底店", "platform": "OFFLINE"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "定价客户", "phone": "13800002222"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "全新无成本原料", "cas_no": "0000-00-1"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "NOCOST-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    # 故意不做采购入库 / 不建报价：resolve_sku_current_cost 返回 NONE
    return {"shop": shop, "cust": cust, "sku": sku}


def _payload(m, item):
    return {
        "shop_id": m["shop"]["id"],
        "order_channel": "OFFLINE",
        "customer_id": m["cust"]["id"],
        "paid": True,
        "items": [item],
    }


def test_negative_markup_without_cost_also_requires_manual(client, auth_headers):
    # 负 markup 不被 schema 禁止，但在完全无成本时同样不能加在 0 上定价
    m = _setup_no_cost(client, auth_headers)
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_payload(
            m,
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "markup_amount": "-5",
            },
        ),
    )
    assert resp.status_code in (400, 422)
    msg = json.dumps(resp.get_json(), ensure_ascii=False)
    assert "manual_cost_price" in msg or "成本" in msg


def test_markup_without_any_cost_blocked(client, auth_headers):
    m = _setup_no_cost(client, auth_headers)
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_payload(
            m,
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "markup_amount": "10",
            },
        ),
    )
    # 业务拦截（非 pydantic），提示补 manual_cost_price 或直接录单价
    assert resp.status_code in (400, 422)
    msg = json.dumps(resp.get_json(), ensure_ascii=False)
    assert "manual_cost_price" in msg or "成本" in msg


def test_markup_with_manual_cost_succeeds(client, auth_headers):
    m = _setup_no_cost(client, auth_headers)
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_payload(
            m,
            {
                "sku_id": m["sku"]["id"],
                "quantity": "2",
                "unit": "kg",
                "manual_cost_price": "50.0000",
                "markup_amount": "10.0000",
            },
        ),
    )
    assert resp.status_code in (200, 201), resp.get_json()
    order = resp.get_json()["data"]
    item = order["items"][0]
    # 成本 50 + 加价 10 = 60/kg；2kg 合计 120
    assert Decimal(str(item["unit_price"])) == Decimal("60.0000")
    assert Decimal(str(item["cost_price_snapshot"])) == Decimal("50.0000")
    assert Decimal(str(order["pay_amount"])) == Decimal("120.00")


def test_manual_price_without_cost_allowed_and_audited(app, client, auth_headers):
    m = _setup_no_cost(client, auth_headers)
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json=_payload(
            m,
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "unit_price": "88.0000",
            },
        ),
    )
    assert resp.status_code in (200, 201), resp.get_json()
    order_id = resp.get_json()["data"]["id"]

    with app.app_context():
        log = (
            db.session.query(AuditLog)
            .filter_by(module="order", action="create", biz_id=str(order_id))
            .first()
        )
        detail = json.loads(log.detail_json)
        missing = detail.get("missing_cost_items") or []
        assert len(missing) == 1
        assert missing[0]["sku_id"] == m["sku"]["id"]
        assert Decimal(missing[0]["unit_price"]) == Decimal("88.0000")


def test_free_line_without_cost_not_flagged_missing(app, client, auth_headers):
    m = _setup_no_cost(client, auth_headers)
    # 正常收费行 + 无成本赠品
    payload = _payload(
        m,
        {
            "sku_id": m["sku"]["id"],
            "quantity": "1",
            "unit": "kg",
            "unit_price": "88.0000",
        },
    )
    payload["items"].append(
        {
            "sku_id": m["sku"]["id"],
            "quantity": "0.1",
            "unit": "kg",
            "line_type": "GIFT",
            "line_reason": "新品无成本随赠",
        }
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
        detail = json.loads(log.detail_json)
        # 只有收费行进 missing，赠品不进
        missing = detail.get("missing_cost_items") or []
        assert len(missing) == 1
        free_items = detail.get("free_line_items") or []
        assert len(free_items) == 1
        assert free_items[0]["cost_source"] == "NONE"
