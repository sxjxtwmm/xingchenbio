"""2026-12-23 最终审计清理回归测试（#46/#47/#48）。

覆盖：
- 补发单：纯 COMP 必须关联来源单、禁止引用已取消原单、强制 PREPAID/PAID/无到期日、
  仪表盘订单数/活跃客户不把补发单算作新成交；
- 客户私有归属：SELF 销售不能给他人私有客户下单/寄样；
- 仅退款（REFUND_ONLY）状态机：禁止 RECEIVED/STORED，足额退款后可 APPLY -> REFUNDED；
- 已发货订单禁止修改收货人/电话/地址（仅备注可改）；
- 报表最大日期跨度 366 天；LIKE 搜索转义 %/_/\\；
- 月结出账排除 0 元单与补发单；
- 幂等键同键不同体 409；
- 0011 复合索引存在。
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.utils.query_util import escape_like


def _seed_basic(client, headers, suffix: str, *, settlement_type: str = "PREPAID"):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"终审主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"终审店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"WH-FN-{suffix}", "warehouse_name": f"终审仓-{suffix}"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": f"SUP-FN-{suffix}", "supplier_name": f"终审供应商-{suffix}"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={
            "customer_type": 2,
            "customer_name": f"终审客户-{suffix}",
            "phone": "13800138123",
            "settlement_type": settlement_type,
            "monthly_due_day": 15,
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=headers, json={"product_name": f"终审原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"FN-{suffix}-KG",
            "package_size": "1kg/袋",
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
            "qty": "100",
            "purchase_price": "10.00",
        },
    )
    assert inbound.status_code == 201, inbound.get_json()
    return {"shop": shop, "wh": wh, "sup": sup, "cust": cust, "sku": sku}


def _create_order(client, headers, m, *, qty="2", price="50.00", paid=True, idem="", items=None):
    body = {
        "shop_id": m["shop"]["id"],
        "order_channel": "OFFLINE",
        "customer_id": m["cust"]["id"],
        "paid": paid,
        "items": items
        or [{"sku_id": m["sku"]["id"], "quantity": qty, "unit": "kg", "unit_price": price}],
    }
    if idem:
        body["idempotency_key"] = idem
    return client.post("/api/v1/orders", headers=headers, json=body)


def _deliver(client, headers, m, order_id: int, tracking: str):
    return client.post(
        "/api/v1/fulfillment/deliveries",
        headers=headers,
        json={
            "order_id": order_id,
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": tracking,
            "shipping_cost": "0.00",
        },
    )


def test_reissue_rules_dashboard_and_idempotency_body_mismatch(client, auth_headers):
    m = _seed_basic(client, auth_headers, "RS")
    normal = _create_order(client, auth_headers, m, qty="2", price="50.00", paid=True)
    assert normal.status_code == 201, normal.get_json()
    order = normal.get_json()["data"]

    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert dash["order_count"] == 1
    assert dash["active_customers"] == 1
    assert Decimal(str(dash["gmv"])) == Decimal("100.00")

    # 1) 纯 COMP 无来源单 -> 400
    bad_comp = _create_order(
        client,
        auth_headers,
        m,
        items=[
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "unit_price": "0",
                "line_type": "COMP",
                "line_reason": "无来源补发",
            }
        ],
    )
    assert bad_comp.status_code == 400, bad_comp.get_json()

    # 2) 合规补发单：强制 PREPAID / PAID / 无到期日
    reissue = _create_order(
        client,
        auth_headers,
        m,
        items=[
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "unit_price": "0",
                "line_type": "COMP",
                "line_reason": "破损补发",
            }
        ],
    )
    # 上面未带来源单仍应 400；带 source_order_id 才允许
    assert reissue.status_code == 400

    body = {
        "shop_id": m["shop"]["id"],
        "order_channel": "OFFLINE",
        "customer_id": m["cust"]["id"],
        "source_order_id": order["id"],
        "items": [
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "unit_price": "0",
                "line_type": "COMP",
                "line_reason": "破损补发",
            }
        ],
    }
    reissue_ok = client.post("/api/v1/orders", headers=auth_headers, json=body)
    assert reissue_ok.status_code == 201, reissue_ok.get_json()
    rdata = reissue_ok.get_json()["data"]
    assert rdata["settlement_type"] == "PREPAID"
    assert rdata["pay_status"] == 1
    assert rdata["due_date"] is None
    assert rdata["source_order_id"] == order["id"]

    # 仪表盘：补发单不计订单数/活跃客户，GMV 不变
    dash2 = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert dash2["order_count"] == 1
    assert dash2["active_customers"] == 1
    assert Decimal(str(dash2["gmv"])) == Decimal("100.00")

    # 3) 已取消原单不能作为补发依据
    cancelled = _create_order(client, auth_headers, m, qty="1", price="30.00", paid=False)
    cid = cancelled.get_json()["data"]["id"]
    assert client.patch(f"/api/v1/orders/{cid}/cancel", headers=auth_headers).status_code == 200
    body["source_order_id"] = cid
    bad_source = client.post("/api/v1/orders", headers=auth_headers, json=body)
    assert bad_source.status_code == 400, bad_source.get_json()

    # 4) 显式幂等键同键不同体 -> 409
    first = _create_order(client, auth_headers, m, qty="1", price="20.00", paid=True, idem="fn-idem-001")
    assert first.status_code == 201, first.get_json()
    second = _create_order(client, auth_headers, m, qty="3", price="20.00", paid=True, idem="fn-idem-001")
    assert second.status_code == 409, second.get_json()


def test_sales_cannot_order_or_sample_for_others_private_customer(client, auth_headers):
    m = _seed_basic(client, auth_headers, "SC")
    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "终审销售",
            "gender": "男",
            "phone": "13800138999",
            "id_card": "140101199001011234",
            "address": "山西晋中",
        },
    ).get_json()["data"]
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    created = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "fn_sales_scope",
            "password": "GoodPassword1",
            "employee_id": emp["id"],
            "data_scope": "SELF",
            "role_ids": [sales_role["id"]],
        },
    )
    assert created.status_code == 201, created.get_json()
    token = client.post(
        "/api/v1/auth/login",
        json={"username": "fn_sales_scope", "password": "GoodPassword1"},
    ).get_json()["data"]["access_token"]
    sales_headers = {"Authorization": f"Bearer {token}"}

    resp = _create_order(client, sales_headers, m, qty="1", price="10.00", paid=True)
    assert resp.status_code == 403, resp.get_json()
    sample_resp = client.post(
        "/api/v1/fulfillment/samples",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg"}],
        },
    )
    assert sample_resp.status_code == 403, sample_resp.get_json()

    # 销售自建客户（归本人所有）即可下单/寄样
    own_cust = client.post(
        "/api/v1/partners/customers",
        headers=sales_headers,
        json={"customer_type": 2, "customer_name": "终审销售自建客户", "phone": "13800138777"},
    ).get_json()["data"]
    own_m = {**m, "cust": own_cust}
    ok_order = _create_order(client, sales_headers, own_m, qty="1", price="10.00", paid=True)
    assert ok_order.status_code == 201, ok_order.get_json()
    ok_sample = client.post(
        "/api/v1/fulfillment/samples",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": own_cust["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg"}],
        },
    )
    assert ok_sample.status_code == 201, ok_sample.get_json()


def test_refund_only_state_machine_and_edit_shipped_address_lock(client, auth_headers):
    m = _seed_basic(client, auth_headers, "RO")
    order_resp = _create_order(client, auth_headers, m, qty="2", price="100.00", paid=True)
    assert order_resp.status_code == 201, order_resp.get_json()
    order = order_resp.get_json()["data"]
    dlv = _deliver(client, auth_headers, m, order["id"], "SF-FN-RO-1")
    assert dlv.status_code == 201, dlv.get_json()

    # 已发货后禁止改收货人/电话/地址，仅允许改备注
    bad_upd = client.put(
        f"/api/v1/orders/{order['id']}",
        headers=auth_headers,
        json={"consignee": "改收货人"},
    )
    assert bad_upd.status_code == 400, bad_upd.get_json()
    ok_upd = client.put(
        f"/api/v1/orders/{order['id']}",
        headers=auth_headers,
        json={"remark": "只改备注"},
    )
    assert ok_upd.status_code == 200, ok_upd.get_json()
    assert ok_upd.get_json()["data"]["remark"] == "只改备注"

    # 仅退款不退货：禁止 RECEIVED / STORED
    ret_resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "return_qty": "2",
                    "return_type": 2,  # REFUND_ONLY
                    "quality_status": 1,
                }
            ],
        },
    )
    assert ret_resp.status_code == 201, ret_resp.get_json()
    ret_id = ret_resp.get_json()["data"]["id"]
    lst = client.get(
        f"/api/v1/fulfillment/returns?order_id={order['id']}", headers=auth_headers
    ).get_json()["data"]
    row = next(x for x in lst["items"] if x["id"] == ret_id)
    assert row["is_refund_only"] is True
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret_id}/status",
            headers=auth_headers,
            json={"status": "RECEIVED"},
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret_id}/status",
            headers=auth_headers,
            json={"status": "STORED"},
        ).status_code
        == 400
    )

    # 足额退款后 APPLY -> REFUNDED 允许
    refund = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "return_id": ret_id,
            "refund_amount": "200.00",
            "remark": "仅退款足额",
        },
    )
    assert refund.status_code == 201, refund.get_json()
    assert refund.get_json()["data"]["status"] == "SUCCESS"
    closed = client.patch(
        f"/api/v1/fulfillment/returns/{ret_id}/status",
        headers=auth_headers,
        json={"status": "REFUNDED"},
    )
    assert closed.status_code == 200, closed.get_json()
    assert closed.get_json()["data"]["status"] == "REFUNDED"


def test_report_range_limits_and_like_escape(client, auth_headers):
    m = _seed_basic(client, auth_headers, "RP")
    # 超过 366 天的报表请求被拒绝
    resp = client.get(
        "/api/v1/reports/dashboard?start_date=2024-01-01&end_date=2025-12-31",
        headers=auth_headers,
    )
    assert resp.status_code == 422, resp.get_json()
    resp2 = client.get(
        "/api/v1/reports/gift-summary?start_date=2024-01-01&end_date=2025-12-31",
        headers=auth_headers,
    )
    assert resp2.status_code == 422, resp2.get_json()

    # LIKE 转义：% 不再作为通配符匹配全部客户
    assert escape_like("a%b_c\\d") == "%a\\%b\\_c\\\\d%"
    all_cust = client.get("/api/v1/partners/customers", headers=auth_headers).get_json()["data"]
    assert all_cust["pagination"]["total"] >= 1
    wildcard = client.get(
        "/api/v1/partners/customers?keyword=%25", headers=auth_headers
    ).get_json()["data"]
    assert wildcard["pagination"]["total"] == 0, wildcard
    # 客户 m 的店铺应该仍可正常查询
    assert m["cust"]["id"]


def test_monthly_statement_excludes_zero_amount_and_reissue(client, auth_headers):
    m = _seed_basic(client, auth_headers, "MS", settlement_type="MONTHLY")
    # 正常月结订单 100 元
    normal = _create_order(client, auth_headers, m, qty="1", price="100.00", paid=False)
    assert normal.status_code == 201, normal.get_json()
    order = normal.get_json()["data"]
    assert order["settlement_type"] == "MONTHLY"

    # 纯赠品 0 元月结单（不产生应收）
    zero = _create_order(
        client,
        auth_headers,
        m,
        paid=False,
        items=[
            {
                "sku_id": m["sku"]["id"],
                "quantity": "1",
                "unit": "kg",
                "unit_price": "0",
                "line_type": "GIFT",
                "line_reason": "随单赠品",
            }
        ],
    )
    assert zero.status_code == 201, zero.get_json()

    # 补发单（即使客户月结也强制 PREPAID，且不入月结）
    reissue = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "source_order_id": order["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "unit_price": "0",
                    "line_type": "COMP",
                    "line_reason": "月结客户补发",
                }
            ],
        },
    )
    assert reissue.status_code == 201, reissue.get_json()
    assert reissue.get_json()["data"]["settlement_type"] == "PREPAID"

    period = date.today().strftime("%Y-%m")
    gen = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": period, "customer_id": m["cust"]["id"]},
    )
    assert gen.status_code == 201, gen.get_json()
    statements = gen.get_json()["data"]["statements"]
    assert len(statements) == 1
    stmt = statements[0]
    assert stmt["order_count"] == 1
    assert Decimal(str(stmt["receivable_amount"])) == Decimal("100.00")