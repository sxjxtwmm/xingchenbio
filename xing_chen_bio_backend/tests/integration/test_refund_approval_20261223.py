"""P2-5 / #31-B 大额退款审核状态机（2026-12-23）。

阈值 REFUND_APPROVAL_THRESHOLD：
- 未配置/<=0：财务登记即 SUCCESS 入账（默认，不卡日常）；
- 达到阈值：创建为 PENDING，不回写付款状态/不关闭退货单/不冲账单，审批通过才入账；
- 驳回为 REJECTED，无资金副作用，可重新发起；
- 审批通过时在订单行锁内重新做金额终校，待审期间额度被占用则审批失败且仍为 PENDING；
- finance:approve 不授予预设财务角色（大额由管理员/被授权角色复核）。
"""

from __future__ import annotations

from decimal import Decimal

from app.core.permissions import BUILTIN_PERMISSIONS, PRESET_ROLE_TEMPLATES


def _seed_basic(client, headers, suffix: str):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"审核主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"审核店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"WH-AP-{suffix}", "warehouse_name": f"审核仓-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=headers, json={"product_name": f"审核原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"AP-{suffix}-KG",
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
            "customer_type": 2,
            "customer_name": f"审核客户-{suffix}",
            "license_name": f"审核客户-{suffix}有限公司",
            "credit_code": f"91310000AP{suffix.ljust(6, '0')}",
            "settlement_type": "PREPAID",
        },
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "sku": sku, "customer": customer}


def _paid_order(client, headers, m, *, idem: str, qty="5", price="100.00"):
    resp = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["customer"]["id"],
            "paid": True,
            "idempotency_key": idem,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": qty, "unit": "kg", "unit_price": price}
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _order_pay_status(client, headers, order_id) -> int:
    return client.get(f"/api/v1/orders/{order_id}", headers=headers).get_json()["data"][
        "pay_status"
    ]


def test_threshold_disabled_refund_instant_success(app, client, auth_headers):
    app.config["REFUND_APPROVAL_THRESHOLD"] = None
    m = _seed_basic(client, auth_headers, "OFF")
    order = _paid_order(client, auth_headers, m, idem="ap-off-order")

    resp = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "120.00"},
    )
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()["data"]
    assert data["status"] == "SUCCESS"
    assert data["refund_time"]
    # 部分退款后净收 380、剩余应收 380，仍为已付款
    assert _order_pay_status(client, auth_headers, order["id"]) == 1


def test_large_refund_pending_then_approve(app, client, auth_headers):
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("100")
    m = _seed_basic(client, auth_headers, "AP")
    order = _paid_order(client, auth_headers, m, idem="ap-approve-order")
    assert _order_pay_status(client, auth_headers, order["id"]) == 1

    # 全额退款 500 达到阈值 -> PENDING，订单付款状态不变、refund_time 为空
    pending = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "500.00", "remark": "大额退款待审"},
    )
    assert pending.status_code == 201, pending.get_json()
    pdata = pending.get_json()["data"]
    rid = pdata["id"]
    assert pdata["status"] == "PENDING"
    assert pdata["refund_time"] is None
    assert _order_pay_status(client, auth_headers, order["id"]) == 1

    # 审批通过 -> SUCCESS，入账并把订单回写为未付款
    approved = client.post(
        f"/api/v1/orders/refunds/{rid}/approve",
        headers=auth_headers,
        json={"remark": "老板同意"},
    )
    assert approved.status_code == 200, approved.get_json()
    adata = approved.get_json()["data"]
    assert adata["status"] == "SUCCESS"
    assert adata["refund_time"]
    assert adata["review_remark"] == "老板同意"
    assert _order_pay_status(client, auth_headers, order["id"]) == 0

    # 重复审批幂等：仍返回 SUCCESS，不重复入账/报错
    again = client.post(
        f"/api/v1/orders/refunds/{rid}/approve", headers=auth_headers, json={}
    )
    assert again.status_code == 200
    assert again.get_json()["data"]["status"] == "SUCCESS"


def test_reject_pending_and_reapply(app, client, auth_headers):
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("100")
    m = _seed_basic(client, auth_headers, "RJ")
    order = _paid_order(client, auth_headers, m, idem="ap-reject-order")

    rid = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "200.00"},
    ).get_json()["data"]["id"]

    # 驳回原因必填
    bad = client.post(
        f"/api/v1/orders/refunds/{rid}/reject", headers=auth_headers, json={"reason": "  "}
    )
    assert bad.status_code == 422

    rejected = client.post(
        f"/api/v1/orders/refunds/{rid}/reject",
        headers=auth_headers,
        json={"reason": "凭证不足，暂缓"},
    )
    assert rejected.status_code == 200, rejected.get_json()
    rdata = rejected.get_json()["data"]
    assert rdata["status"] == "REJECTED"
    assert rdata["review_remark"] == "凭证不足，暂缓"
    # 驳回不动付款状态
    assert _order_pay_status(client, auth_headers, order["id"]) == 1

    # 驳回单不占额度，可重新发起一笔（仍按阈值进入 PENDING）
    reapply = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "200.00", "idempotency_key": "reapply-1"},
    )
    assert reapply.status_code == 201
    assert reapply.get_json()["data"]["status"] == "PENDING"


def test_approve_final_limit_conflict_keeps_pending(app, client, auth_headers):
    # 阈值 300：>=300 待审，<300 小额可直接成功，用以制造待审期间额度被占用
    app.config["REFUND_APPROVAL_THRESHOLD"] = Decimal("300")
    m = _seed_basic(client, auth_headers, "CF")
    order = _paid_order(client, auth_headers, m, idem="ap-conflict-order")

    rid = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "300.00", "idempotency_key": "pending-300"},
    ).get_json()["data"]["id"]

    # 待审期间另一笔 250 小额直接退款成功，剩余可退仅 250
    ok_small = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "250.00", "idempotency_key": "success-250"},
    )
    assert ok_small.status_code == 201
    assert ok_small.get_json()["data"]["status"] == "SUCCESS"

    # 审批 300 时终校超额 -> 400，退款仍为 PENDING，未被置成功
    approve = client.post(
        f"/api/v1/orders/refunds/{rid}/approve", headers=auth_headers, json={}
    )
    assert approve.status_code == 400
    detail = client.get(
        f"/api/v1/orders/refunds?order_id={order['id']}&status=PENDING",
        headers=auth_headers,
    ).get_json()["data"]
    items = detail["items"] if isinstance(detail, dict) and "items" in detail else detail
    assert any(it["id"] == rid and it["status"] == "PENDING" for it in items)


def test_finance_preset_cannot_approve_but_perm_exists():
    assert any(p[0] == "finance:approve" for p in BUILTIN_PERMISSIONS)
    finance_role = next(r for r in PRESET_ROLE_TEMPLATES if r["role_code"] == "finance")
    assert "finance:approve" not in finance_role["perms"]
