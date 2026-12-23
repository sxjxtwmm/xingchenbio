"""P1-3 非退货应收贷项调整（红冲/折让/坏账）（2026-12-23）。

不退还现金、直接冲减赊销未收应收：
- 落为 method=credit_memo 的 SUCCESS 退款，复用客户信用/账单/报表贷项聚合；
- 上限是“未收应收”，已收现部分的减免必须走现金退款，不能挂应收冲减；
- 退货数量类 kind 不允许走本入口；原因必填；支持幂等。
"""

from __future__ import annotations

from decimal import Decimal


def _seed(client, headers, suffix: str):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"红冲主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"红冲店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"WH-ADJ-{suffix}", "warehouse_name": f"红冲仓-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=headers, json={"product_name": f"红冲原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"ADJ-{suffix}-KG",
            "package_size": "25kg/桶",
            "base_unit": "kg",
            "aux_unit": "桶",
            "unit_conversion": "25.0000",
        },
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={
            "customer_type": 1,
            "customer_name": f"月结红冲客户-{suffix}",
            "license_name": f"月结红冲客户-{suffix}有限公司",
            "credit_code": f"91310000ADJ{suffix.ljust(7, '0')}",
            "contact_person": "李财务",
            "phone": "13800138002",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "50000.00",
        },
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "sku": sku, "customer": customer}


def _credit_unpaid(client, headers, customer_id) -> Decimal:
    data = client.get(
        f"/api/v1/partners/customers/{customer_id}/credit-summary", headers=headers
    ).get_json()["data"]
    return Decimal(data["unpaid_amount"])


def _credit_order(client, headers, m, *, idem: str, qty="10", price="100.00"):
    resp = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["customer"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "idempotency_key": idem,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": qty, "unit": "kg", "unit_price": price}
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def test_allowance_reduces_receivable_and_idempotent(client, auth_headers):
    m = _seed(client, auth_headers, "AL")
    order = _credit_order(client, auth_headers, m, idem="adj-al-order")
    assert _credit_unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("1000.00")

    payload = {
        "order_id": order["id"],
        "amount": "200.00",
        "adjust_kind": "PRICE_DIFF",
        "reason": "批量到货折让",
        "idempotency_key": "adj-al-200",
    }
    resp = client.post("/api/v1/orders/adjustments", headers=auth_headers, json=payload)
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()["data"]
    assert data["status"] == "SUCCESS"
    assert data["refund_method"] == "credit_memo"
    assert data["refund_kind"] == "PRICE_DIFF"
    assert data["refund_no"].startswith("CM")

    assert _credit_unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("800.00")

    # 同幂等键重放返回同一记录，不重复冲减
    again = client.post("/api/v1/orders/adjustments", headers=auth_headers, json=payload)
    assert again.status_code == 201
    assert again.get_json()["data"]["id"] == data["id"]
    assert _credit_unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("800.00")


def test_adjustment_capped_by_unpaid_and_paid_part_needs_cash_refund(client, auth_headers):
    m = _seed(client, auth_headers, "CAP")
    order = _credit_order(client, auth_headers, m, idem="adj-cap-order")

    # 已收 600，剩余未收 400
    pay = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "600.00"},
    )
    assert pay.status_code == 201
    assert _credit_unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("400.00")

    # 试图用应收冲减 500：其中 100 对应已收现，应被拦截并提示走现金退款
    over = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "amount": "500.00",
            "adjust_kind": "COMPENSATION",
            "reason": "质量赔偿",
        },
    )
    assert over.status_code == 400
    assert "现金退款" in over.get_json()["message"]

    # 未收 400 做坏账核销成功，订单变为已付款（应收 600 = 净收 600）
    ok = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "amount": "400.00",
            "adjust_kind": "BAD_DEBT",
            "reason": "客户倒闭尾款无法收回",
        },
    )
    assert ok.status_code == 201, ok.get_json()
    assert ok.get_json()["data"]["refund_kind"] == "BAD_DEBT"
    assert _credit_unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("0.00")
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["pay_status"] == 1


def test_invalid_kind_and_empty_reason_rejected(client, auth_headers):
    m = _seed(client, auth_headers, "VAL")
    order = _credit_order(client, auth_headers, m, idem="adj-val-order")

    bad_kind = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "amount": "10.00",
            "adjust_kind": "RETURN_GOODS",
            "reason": "应走退货",
        },
    )
    assert bad_kind.status_code == 422

    empty_reason = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "amount": "10.00",
            "adjust_kind": "OTHER",
            "reason": "   ",
        },
    )
    assert empty_reason.status_code == 422
