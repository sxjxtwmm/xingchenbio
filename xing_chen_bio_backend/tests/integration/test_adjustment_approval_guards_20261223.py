"""2026-12-23 资金审批收口回归（本轮 P0/P1 修复）。

覆盖：
1. 非退货应收调整（折让/赔偿/坏账）达到 REFUND_APPROVAL_THRESHOLD 时先落 PENDING，
   不冲减客户应收；审批通过后才按 credit_memo 入账冲减，重复审批幂等。
2. 存在 PENDING（待审批）退款时禁止取消订单，避免审批中的资金单被作废订单绕过。

测试默认阈值为空（登记即入账），用例内通过 app.config 显式打开阈值。
"""

from __future__ import annotations

from decimal import Decimal


def _seed(client, headers, suffix: str, *, settlement: str):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"审批收口主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"审批收口店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"WH-GUARD-{suffix}", "warehouse_name": f"审批收口仓-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=headers, json={"product_name": f"审批收口原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"GD-{suffix}-KG",
            "package_size": "25kg/桶",
            "base_unit": "kg",
            "aux_unit": "桶",
            "unit_conversion": "25.0000",
        },
    ).get_json()["data"]

    customer_payload = {
        "customer_type": 2 if settlement == "PREPAID" else 1,
        "customer_name": f"审批收口客户-{suffix}",
        "license_name": f"审批收口客户-{suffix}有限公司",
        "credit_code": f"91310000GD{suffix.ljust(6, '0')}",
        "settlement_type": settlement,
        "contact_person": "王财务",
        "phone": "13800138003",
    }
    if settlement == "MONTHLY":
        customer_payload["monthly_due_day"] = 15
        customer_payload["credit_limit"] = "50000.00"
    customer = client.post(
        "/api/v1/partners/customers", headers=headers, json=customer_payload
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "sku": sku, "customer": customer}


def _create_order(client, headers, m, *, idem: str, paid: bool, qty="10", price="100.00"):
    resp = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["customer"]["id"],
            "paid": paid,
            "settlement_type": "PREPAID" if paid else "MONTHLY",
            "idempotency_key": idem,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": qty, "unit": "kg", "unit_price": price}
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _unpaid(client, headers, customer_id) -> Decimal:
    data = client.get(
        f"/api/v1/partners/customers/{customer_id}/credit-summary", headers=headers
    ).get_json()["data"]
    return Decimal(data["unpaid_amount"])


def test_receivable_adjustment_pending_until_approved(app, client, auth_headers):
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("100")
    m = _seed(client, auth_headers, "ADP", settlement="MONTHLY")
    order = _create_order(client, auth_headers, m, idem="guard-adj-order", paid=False)
    assert _unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("1000.00")

    # 200 >= 100：落 PENDING，不冲减应收
    pending = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "amount": "200.00",
            "adjust_kind": "PRICE_DIFF",
            "reason": "批量折让待审批",
            "idempotency_key": "guard-adj-200",
        },
    )
    assert pending.status_code == 201, pending.get_json()
    pdata = pending.get_json()["data"]
    rid = pdata["id"]
    assert pdata["status"] == "PENDING"
    assert pdata["refund_method"] == "credit_memo"
    assert _unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("1000.00")

    # 审批通过后才冲减未收应收
    approved = client.post(
        f"/api/v1/orders/refunds/{rid}/approve",
        headers=auth_headers,
        json={"remark": "同意折让"},
    )
    assert approved.status_code == 200, approved.get_json()
    assert approved.get_json()["data"]["status"] == "SUCCESS"
    assert _unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("800.00")

    # 重复审批幂等，不二次冲减
    again = client.post(
        f"/api/v1/orders/refunds/{rid}/approve", headers=auth_headers, json={}
    )
    assert again.status_code == 200
    assert again.get_json()["data"]["status"] == "SUCCESS"
    assert _unpaid(client, auth_headers, m["customer"]["id"]) == Decimal("800.00")


def test_pending_refund_blocks_order_cancel(app, client, auth_headers):
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("100")
    m = _seed(client, auth_headers, "PCL", settlement="PREPAID")
    order = _create_order(client, auth_headers, m, idem="guard-cancel-order", paid=True)

    rid = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "200.00", "remark": "待审退款"},
    ).get_json()["data"]["id"]

    cancelled = client.patch(
        f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers, json={}
    )
    assert cancelled.status_code == 400, cancelled.get_json()
    assert "审批" in cancelled.get_json()["message"]

    # 驳回后不再有 PENDING 占用；此时净收款仍 >0，会改由资金守卫拦截（提示先退款），
    # 但不应再是“待审批”拦截，证明 PENDING 状态已释放。
    rejected = client.post(
        f"/api/v1/orders/refunds/{rid}/reject",
        headers=auth_headers,
        json={"reason": "凭证不足"},
    )
    assert rejected.status_code == 200, rejected.get_json()

    after_reject = client.patch(
        f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers, json={}
    )
    assert after_reject.status_code == 400
    assert "审批" not in after_reject.get_json()["message"]
