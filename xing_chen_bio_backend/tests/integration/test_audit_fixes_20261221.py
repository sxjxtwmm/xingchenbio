"""Comprehensive regression tests for the 2026-12-21 full-stack audit fixes.

Covers:
1. Monthly-credit unpaid/partially-paid return restock -> auto Credit Memo (CM...)
   directly deducting MonthlyStatement (even CONFIRMED) & dashboard net_sales without double deduction.
2. Full refund / full credit memo forbids re-payment AND re-shipping on the same order.
3. Partial shipment + REFUND_ONLY no longer blocks physical return of shipped goods (P0-6).
4. SKU unit config validation (aux_unit != base_unit, non-metric aux_unit), historical mutation guard,
   ship_order_batch unconvertible unit guard, sample aux_unit + batch_id + deferred warehouse_id.
5. Sales RBAC: CAN see SKU cost_price and batch purchase_price, CANNOT see supplier_id/purchase_order_id;
   warehouse/purchaser (COMPANY scope without report:read/finance:read) cannot see company-wide GMV.
6. Expired return quarantine sets quality_status=4 (EXPIRED_QUARANTINE) and does not reduce COGS;
   64-char batch_no preserves -DEFECT/-EXPIRED suffix; cannot merge into -DEFECT; scrap from_locked.
7. Customer merge migrates MonthlyStatement; global SupplierQuote usable in PO;
   purchase receive uses IdempotencyRecord (even with quotes in key); warehouse_id=0 rejected on inbound.
8. API robustness: malformed JSON -> 422, invalid ISO dates / inverted range / bad period -> 422,
   huge decimals -> 422, duplicate sku_code -> 409, /auth/refresh unauthorized -> unified 401 JSON,
   payment/refund idempotency_key, brush cost blocked on cancelled order.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


from app.extensions import db
from app.models.inventory import InventoryBatch
from app.models.partner import SupplierQuote


def _future(days: int = 365) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


def _seed_env(client, auth_headers, *, suffix: str = "A"):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": f"审计主体-{suffix}"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": f"审计店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": f"WH-{suffix}", "warehouse_name": f"审计仓-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": f"审计原料-{suffix}"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"AUD-{suffix}-KG",
            "package_size": "25kg/桶",
            "base_unit": "kg",
            "aux_unit": "桶",
            "unit_conversion": "25.0000",
        },
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": f"SUP-{suffix}", "supplier_name": f"审计供应商-{suffix}"},
    ).get_json()["data"]
    cust_monthly = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 1,
            "customer_name": f"月结客户-{suffix}",
            "license_name": f"月结客户-{suffix}有限公司",
            "credit_code": f"91310000AUDM{suffix.ljust(6, '0')}",
            "contact_person": "张采购",
            "phone": "13800138001",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "50000.00",
        },
    ).get_json()["data"]
    cust_prepaid = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": f"现结客户-{suffix}",
            "license_name": f"现结客户-{suffix}有限公司",
            "credit_code": f"91310000AUDP{suffix.ljust(6, '0')}",
            "settlement_type": "PREPAID",
        },
    ).get_json()["data"]
    return {
        "shop": shop,
        "wh": wh,
        "spu": spu,
        "sku": sku,
        "sup": sup,
        "cust_monthly": cust_monthly,
        "cust_prepaid": cust_prepaid,
    }


def _inbound(client, auth_headers, m, *, qty="100.0000", price="50.0000", batch_no="", expire_date=None):
    resp = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "batch_no": batch_no,
            "qty": qty,
            "purchase_price": price,
            "expire_date": expire_date or _future(365),
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def test_monthly_return_auto_credit_memo_unpaid_and_confirmed_statement(client, auth_headers):
    """月结未收款订单在账单已确认后发生退货入库，应自动生成贷项调整(CM)直接扣减月结账单与净销售额。"""
    m = _seed_env(client, auth_headers, suffix="CM1")
    _inbound(client, auth_headers, m, qty="100", price="50.00")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_monthly"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert order["pay_amount"] == "1000.00"
    assert order["pay_status"] == 0

    # 生成当月月结对账单并确认 (CONFIRMED)
    period = date.today().strftime("%Y-%m")
    gen = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": period, "customer_id": m["cust_monthly"]["id"]},
    )
    assert gen.status_code == 201
    stmt = gen.get_json()["data"]["statements"][0]
    assert Decimal(stmt["receivable_amount"]) == Decimal("1000.00")
    assert client.patch(
        f"/api/v1/orders/statements/{stmt['id']}/confirm", headers=auth_headers
    ).status_code == 200

    # 发货 10kg
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
        },
    ).status_code == 201

    # 退货 4kg (APPLY -> STORED)
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "return_qty": "4",
                    "return_type": 1,
                    "quality_status": 1,
                }
            ],
        },
    ).get_json()["data"]
    assert ret["status"] == "APPLY"

    stored_resp = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={"status": "STORED"},
    )
    assert stored_resp.status_code == 200
    stored_data = stored_resp.get_json()["data"]
    assert stored_data["status"] == "REFUNDED"
    cm = stored_data["credit_memo"]
    assert cm["refund_no"].startswith("CM")
    assert cm["refund_method"] == "credit_memo"
    assert Decimal(cm["refund_amount"]) == Decimal("400.00")

    # 确认后的月结账单被直接冲减至 600.00
    stmt_after = client.get(
        f"/api/v1/orders/statements/{stmt['id']}", headers=auth_headers
    ).get_json()["data"]
    assert Decimal(stmt_after["refund_amount"]) == Decimal("400.00")
    assert Decimal(stmt_after["receivable_amount"]) == Decimal("600.00")
    assert Decimal(stmt_after["paid_amount"]) == Decimal("0.00")
    assert Decimal(stmt_after["unpaid_amount"]) == Decimal("600.00")
    assert stmt_after["status"] == "CONFIRMED"

    # 经营看板净销售额 = 1000 - 400 = 600；COGS = (10-4)*50 = 300
    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert Decimal(dash["net_sales"]) == Decimal("600.00")
    assert Decimal(dash["cogs"]) == Decimal("300.00")

    # 客户信用概览待收 = 600
    credit = client.get(
        f"/api/v1/partners/customers/{m['cust_monthly']['id']}/credit-summary",
        headers=auth_headers,
    ).get_json()["data"]
    assert Decimal(credit["unpaid_amount"]) == Decimal("600.00")

    # 超收 601 被拦截；核销 600 成功并结清账单
    assert client.post(
        f"/api/v1/orders/statements/{stmt['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "601.00", "pay_method": "bank_transfer"},
    ).status_code == 400
    settle_ok = client.post(
        f"/api/v1/orders/statements/{stmt['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "600.00", "pay_method": "bank_transfer", "idempotency_key": "st-cm1-ok"},
    )
    assert settle_ok.status_code == 200
    assert settle_ok.get_json()["data"]["status"] == "SETTLED"
    # 同幂等键重放月结核销：返回首次核销结果（含相同分摊明细），不重复生成收款
    replay_settle = client.post(
        f"/api/v1/orders/statements/{stmt['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "600.00", "pay_method": "bank_transfer", "idempotency_key": "st-cm1-ok"},
    )
    assert replay_settle.status_code == 200
    replay_data = replay_settle.get_json()["data"]
    assert replay_data["status"] == "SETTLED"
    assert replay_data["allocations"] == settle_ok.get_json()["data"]["allocations"]


def test_monthly_partially_paid_credit_memo_no_double_deduct(client, auth_headers):
    """部分已收款的月结订单触发贷项调整时，不得把贷项冲减重复从现金已收里扣除。"""
    m = _seed_env(client, auth_headers, suffix="CM2")
    _inbound(client, auth_headers, m, qty="100", price="50.00")

    # 场景1：订单 ¥1000，已收 ¥300（未收 700），退货 ¥400 -> 贷项调整 ¥400，剩余待收应为 300（而非 600）
    o1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_monthly"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "idempotency_key": "cm2-order-1",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o1["id"], "pay_amount": "300.00"},
    ).status_code == 201
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o1["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
        },
    ).status_code == 201
    ret1 = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o1["id"],
            "auto_store": True,
            "items": [{"order_item_id": o1["items"][0]["id"], "return_qty": "4", "return_type": 1, "quality_status": 1}],
        },
    ).get_json()["data"]
    assert ret1["status"] == "REFUNDED"
    assert Decimal(ret1["credit_memo"]["refund_amount"]) == Decimal("400.00")

    credit1 = client.get(
        f"/api/v1/partners/customers/{m['cust_monthly']['id']}/credit-summary",
        headers=auth_headers,
    ).get_json()["data"]
    assert Decimal(credit1["unpaid_amount"]) == Decimal("300.00")

    # 补收剩余 ¥300 成功（传入新幂等键以区分第一笔等额收款），且订单标记为已付款
    assert client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o1["id"], "pay_amount": "300.00", "idempotency_key": "cm2-pay-final-300"},
    ).status_code == 201
    assert client.get(f"/api/v1/orders/{o1['id']}", headers=auth_headers).get_json()["data"]["pay_status"] == 1

    # 场景2：订单 ¥1000，已收 ¥800（未收 200），退货 ¥400 -> 贷项调整自动冲抵 ¥200，余 ¥200 可现金退回
    o2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_monthly"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "idempotency_key": "cm2-order-2",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o2["id"], "pay_amount": "800.00"},
    ).status_code == 201
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
        },
    ).status_code == 201
    ret2 = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "auto_store": True,
            "items": [{"order_item_id": o2["items"][0]["id"], "return_qty": "4", "return_type": 1, "quality_status": 1}],
        },
    ).get_json()["data"]
    assert ret2["status"] == "STORED"  # 还有 ¥200 待现金退回
    assert Decimal(ret2["credit_memo"]["refund_amount"]) == Decimal("200.00")

    # 现金退款超过 ¥200 被拦截；退 ¥200 成功并关闭退货单
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o2["id"], "return_id": ret2["id"], "refund_amount": "201.00"},
    ).status_code == 400
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o2["id"], "return_id": ret2["id"], "refund_amount": "200.00"},
    ).status_code == 201
    ret2_after = client.get(f"/api/v1/fulfillment/returns/{ret2['id']}", headers=auth_headers).get_json()["data"]
    assert ret2_after["status"] == "REFUNDED"


def test_full_refund_forbids_repayment_and_reshipping(client, auth_headers):
    """同一订单全额退款或全额应收冲减后，禁止再次收款并发货。"""
    m = _seed_env(client, auth_headers, suffix="FR1")
    _inbound(client, auth_headers, m, qty="50", price="40.00")

    # 现结订单全额退款 -> 禁止再次收款与发货
    o_pre = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "5", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o_pre["id"], "refund_amount": "500.00"},
    ).status_code == 201
    # 禁止手动使用 credit_memo 退款方式
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o_pre["id"], "refund_amount": "10.00", "refund_method": "credit_memo"},
    ).status_code == 400
    # 禁止再次收款
    repay = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o_pre["id"], "pay_amount": "500.00"},
    )
    assert repay.status_code == 400
    # 禁止再次发货
    reship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o_pre["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
        },
    )
    assert reship.status_code == 400


def test_partial_shipment_plus_refund_only_still_allows_physical_return(client, auth_headers):
    """P0-6: 10kg 订单先发 4kg，未发 6kg 走仅退款后，已发的 4kg 仍可正常走退货退款。"""
    m = _seed_env(client, auth_headers, suffix="RO6")
    _inbound(client, auth_headers, m, qty="50", price="40.00")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    oi_id = order["items"][0]["id"]

    # 发 4kg
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": oi_id, "quantity": "4", "unit": "kg"}],
        },
    ).status_code == 201

    # 未发 6kg 走仅退款
    assert client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": oi_id, "return_qty": "6", "return_type": 2}],
        },
    ).status_code == 201

    # 已发 4kg 仍可正常实物退货
    phys_ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "auto_store": True,
            "items": [{"order_item_id": oi_id, "return_qty": "4", "return_type": 1, "quality_status": 1}],
        },
    )
    assert phys_ret.status_code == 201
    # 再退 1kg 必须被拒
    assert client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": oi_id, "return_qty": "1", "return_type": 1}],
        },
    ).status_code == 400


def test_unit_conversion_guards_sku_ship_batch_and_samples(client, auth_headers):
    """SKU 单位校验与修改锁、拆包发货不可换算单位拦截、打样单辅单位/指定批次/延迟选仓。"""
    m = _seed_env(client, auth_headers, suffix="UNI")
    # aux_unit == base_unit 被拒
    assert client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": m["spu"]["id"],
            "sku_code": "BAD-SAME-U",
            "package_size": "1kg/袋",
            "base_unit": "kg",
            "aux_unit": "kg",
            "unit_conversion": "10",
        },
    ).status_code == 400
    # aux_unit 为公制单位被拒
    assert client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": m["spu"]["id"],
            "sku_code": "BAD-METRIC-AUX",
            "package_size": "1kg/袋",
            "base_unit": "kg",
            "aux_unit": "g",
            "unit_conversion": "1000",
        },
    ).status_code == 400

    b1 = _inbound(client, auth_headers, m, qty="100", price="50.00", batch_no="LOT-U1")
    b2 = _inbound(client, auth_headers, m, qty="100", price="60.00", batch_no="LOT-U2", expire_date=_future(730))

    # 存在历史入库批次后，禁止修改 base_unit 或 unit_conversion
    assert client.put(
        f"/api/v1/products/skus/{m['sku']['id']}",
        headers=auth_headers,
        json={"base_unit": "g"},
    ).status_code == 400
    assert client.put(
        f"/api/v1/products/skus/{m['sku']['id']}",
        headers=auth_headers,
        json={"unit_conversion": "10.0000"},
    ).status_code == 400

    # 下单单位可换算为 kg；发货时若实发单位不可换算，仍由发货扣库校验拦截
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    bad_batch_ship = client.post(
        "/api/v1/fulfillment/deliveries/batch",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "packages": [
                {
                    "delivery_type": "SELF",
                    "warehouse_id": m["wh"]["id"],
                    "logistics_company": "顺丰速运",
                    "shipping_cost": "0.00",
                    "items": [{"order_item_id": order["items"][0]["id"], "quantity": "2", "unit": "瓶"}],
                }
            ],
        },
    )
    assert bad_batch_ship.status_code == 400

    # 打样单：1 桶 = 25 kg，指定从 b2 出库，且允许先 warehouse_id=0 创建、寄出时再补仓库
    smp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust_prepaid"]["id"],
            "warehouse_id": 0,
            "items": [{"sku_id": m["sku"]["id"], "batch_id": b2["id"], "quantity": "1", "unit": "桶"}],
        },
    )
    assert smp.status_code == 201
    smp_data = smp.get_json()["data"]
    ship_smp = client.patch(
        f"/api/v1/fulfillment/samples/{smp_data['id']}/status",
        headers=auth_headers,
        json={"status": "SHIPPED", "warehouse_id": m["wh"]["id"], "tracking_no": "SF-SMP-AUX"},
    )
    assert ship_smp.status_code == 200
    # 校验扣的是 b2 且扣了 25kg（b1 仍为 100kg，b2 为 75kg）
    b1_now = client.get(f"/api/v1/inventory/batches/{b1['id']}", headers=auth_headers).get_json()["data"]
    b2_now = client.get(f"/api/v1/inventory/batches/{b2['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(b1_now["available_qty"]) == Decimal("100.0000")
    assert Decimal(b2_now["available_qty"]) == Decimal("75.0000")

    # 打样单以不可换算单位("瓶")寄出被拦截
    bad_smp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust_prepaid"]["id"],
            "warehouse_id": m["wh"]["id"],
            "tracking_no": "SF-BAD-SMP",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "瓶"}],
        },
    )
    assert bad_smp.status_code == 400


def test_sales_rbac_sees_cost_hides_supplier_and_warehouse_cannot_see_company_gmv(client, auth_headers):
    """销售可看底价与采购单价但不可看供应商来源；仓管(COMPANY scope无report:read)不可窥探全公司GMV。"""
    m = _seed_env(client, auth_headers, suffix="RBAC")
    batch = _inbound(client, auth_headers, m, qty="50", price="120.00", expire_date=_future(15))

    # 管理员下一笔 ¥2000 订单
    client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "200.00"}],
        },
    )

    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    wh_role = next(r for r in roles if r["role_code"] == "warehouse")

    emp_s = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "审计销售员",
            "gender": "男",
            "id_card": "310101199201011234",
            "phone": "13700001111",
            "address": "上海市",
        },
    ).get_json()["data"]
    emp_w = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "审计仓管员",
            "gender": "男",
            "id_card": "310101199301011234",
            "phone": "13700002222",
            "address": "上海市",
        },
    ).get_json()["data"]

    u_s = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={"username": "aud_sales_1", "password": "Password123!", "employee_id": emp_s["id"], "data_scope": "SELF"},
    ).get_json()["data"]
    client.put(
        f"/api/v1/auth/users/{u_s['id']}/roles",
        headers=auth_headers,
        json={"role_ids": [sales_role["id"]]},
    )

    u_w = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={"username": "aud_wh_1", "password": "Password123!", "employee_id": emp_w["id"], "data_scope": "COMPANY"},
    ).get_json()["data"]
    client.put(
        f"/api/v1/auth/users/{u_w['id']}/roles",
        headers=auth_headers,
        json={"role_ids": [wh_role["id"]]},
    )

    sales_token = client.post(
        "/api/v1/auth/login",
        json={"username": "aud_sales_1", "password": "Password123!",},
    ).get_json()["data"]["access_token"]
    wh_token = client.post(
        "/api/v1/auth/login",
        json={"username": "aud_wh_1", "password": "Password123!",},
    ).get_json()["data"]["access_token"]
    sales_headers = {"Authorization": f"Bearer {sales_token}"}
    wh_headers = {"Authorization": f"Bearer {wh_token}"}

    # 1. 销售人员：可看底价(cost_price / purchase_price)，但隐藏 supplier_id / purchase_order_id / purchase_item_id
    cat = client.get("/api/v1/products/skus/cost-catalog", headers=sales_headers).get_json()["data"]
    row_cat = next(r for r in cat if r["sku_id"] == m["sku"]["id"])
    assert Decimal(row_cat["cost_price"]) == Decimal("120.0000")

    s_batches = client.get("/api/v1/inventory/batches", headers=sales_headers).get_json()["data"]
    s_b = next(b for b in s_batches if b["id"] == batch["id"])
    assert Decimal(s_b["purchase_price"]) == Decimal("120.0000")
    assert s_b["supplier_id"] is None
    assert s_b["purchase_order_id"] is None
    assert s_b["purchase_item_id"] is None

    s_detail = client.get(f"/api/v1/inventory/batches/{batch['id']}", headers=sales_headers).get_json()["data"]
    assert Decimal(s_detail["purchase_price"]) == Decimal("120.0000")
    assert s_detail["supplier_id"] is None

    s_alerts = client.get("/api/v1/inventory/expiry-alerts?warning_days=60", headers=sales_headers).get_json()["data"]
    s_al = next(b for b in s_alerts if b["id"] == batch["id"])
    assert s_al["supplier_id"] is None

    # 管理员可以看到完整 supplier_id
    a_detail = client.get(f"/api/v1/inventory/batches/{batch['id']}", headers=auth_headers).get_json()["data"]
    assert a_detail["supplier_id"] == m["sup"]["id"]

    # 2. 仓管员无 report:read/finance:read：看看板/SKU动销/销售业绩时自动降级为 SELF，不泄露公司全量 GMV
    w_dash = client.get("/api/v1/reports/dashboard", headers=wh_headers).get_json()["data"]
    assert w_dash["order_count"] == 0
    assert Decimal(w_dash["gmv"]) == Decimal("0.00")
    w_vel = client.get("/api/v1/reports/sku-velocity", headers=wh_headers).get_json()["data"]
    assert w_vel == []
    w_perf = client.get("/api/v1/orders/sales-performance", headers=wh_headers).get_json()["data"]
    assert w_perf == []


def test_expired_return_quarantine_cogs_long_batch_no_and_scrap_from_locked(client, auth_headers):
    """64位长批号隔离后缀不截断、禁止合入-DEFECT、过期退货记quality_status=4且不冲减COGS、报废优先扣锁定。"""
    m = _seed_env(client, auth_headers, suffix="QAR")
    long_bn = "L" * 64
    batch = _inbound(client, auth_headers, m, qty="10", price="100.00", batch_no=long_bn)

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "4", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
        },
    ).status_code == 201

    # 1kg 次品退货 -> 隔离批号必须保留 -DEFECT 且 <= 64 字符
    ret_def = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "auto_store": True,
            "items": [{"order_item_id": order["items"][0]["id"], "return_qty": "1", "return_type": 1, "quality_status": 2}],
        },
    )
    assert ret_def.status_code == 201
    batches_now = client.get("/api/v1/inventory/batches", headers=auth_headers).get_json()["data"]
    defect_batch = next(b for b in batches_now if b["batch_no"].endswith("-DEFECT"))
    assert len(defect_batch["batch_no"]) == 64

    # 禁止向 -DEFECT 隔离批号合入可售库存
    merge_bad = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "batch_no": defect_batch["batch_no"],
            "qty": "5",
            "purchase_price": "100.00",
            "expire_date": _future(365),
        },
    )
    assert merge_bad.status_code == 400

    # 将原批次改为已过期，再以 quality_status=1(良品) 退货 1kg -> 应自动转为 quality_status=4(过期隔离) 且不冲减 COGS
    orm_batch = db.session.get(InventoryBatch, batch["id"])
    orm_batch.expire_date = date.today() - timedelta(days=1)
    db.session.commit()

    ret_exp = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "auto_store": True,
            "items": [{"order_item_id": order["items"][0]["id"], "return_qty": "1", "return_type": 1, "quality_status": 1}],
        },
    )
    assert ret_exp.status_code == 201
    ret_exp_data = ret_exp.get_json()["data"]
    assert ret_exp_data["items"][0]["quality_status"] == 4  # EXPIRED_QUARANTINE

    # COGS 仍为 4 * 100 = 400（1kg次品和1kg过期均不冲减COGS！）
    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert Decimal(dash["cogs"]) == Decimal("400.00")

    # 报废 from_locked=True 优先扣减 locked_qty 而保留 available_qty
    b_lock = _inbound(client, auth_headers, m, qty="10", price="50.00", batch_no="LOT-SCRAP-LOCK")
    assert client.post(
        "/api/v1/inventory/lock",
        headers=auth_headers,
        json={"batch_id": b_lock["id"], "qty": "3"},
    ).status_code == 200
    scrapped = client.post(
        "/api/v1/inventory/scrap",
        headers=auth_headers,
        json={"batch_id": b_lock["id"], "qty": "2", "reason": "销毁锁定隔离品", "from_locked": True},
    ).get_json()["data"]
    assert Decimal(scrapped["available_qty"]) == Decimal("7.0000")
    assert Decimal(scrapped["locked_qty"]) == Decimal("1.0000")


def test_customer_merge_migrates_monthly_statements_and_global_quote_po(client, auth_headers):
    """客户合并同步迁移月结账单；采购单支持全局供应商报价及 IdempotencyRecord 幂等防重；入库拦截 warehouse_id=0。"""
    m = _seed_env(client, auth_headers, suffix="MRG")
    cust2 = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 1,
            "customer_name": "合并目标客户",
            "license_name": "合并目标有限公司",
            "credit_code": "91310000MRG9999999",
            "contact_person": "李采购",
            "phone": "13800138002",
            "settlement_type": "MONTHLY",
        },
    ).get_json()["data"]

    # 为源客户创建月结订单并生成月结账单
    client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_monthly"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "100.00"}],
        },
    )
    st = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": date.today().strftime("%Y-%m"), "customer_id": m["cust_monthly"]["id"]},
    ).get_json()["data"]["statements"][0]

    # 合并客户
    merge_res = client.post(
        "/api/v1/partners/customers/merge",
        headers=auth_headers,
        json={"source_customer_ids": [m["cust_monthly"]["id"]], "target_customer_id": cust2["id"]},
    )
    assert merge_res.status_code == 200
    assert merge_res.get_json()["data"]["migrated_counts"]["monthly_statements"] == 1
    st_after = client.get(f"/api/v1/orders/statements/{st['id']}", headers=auth_headers).get_json()["data"]
    assert st_after["customer_id"] == cust2["id"]

    # 全局报价 (company_id=0) 允许被采购单引用
    gq = SupplierQuote(
        quote_no="QT-GLOBAL-001",
        supplier_id=m["sup"]["id"],
        sku_id=m["sku"]["id"],
        quote_price=Decimal("88.0000"),
        is_tax_included=1,
        min_order_qty=Decimal("1.0000"),
        quote_date=date.today(),
        valid_start_date=date.today(),
        status=1,
    )
    db.session.add(gq)
    db.session.commit()

    po_resp = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "shipping_fee": "10.00",
            "items": [{"sku_id": m["sku"]["id"], "quote_id": gq.id, "quantity": "10", "unit_price": "88.00"}],
        },
    )
    assert po_resp.status_code == 201
    po = po_resp.get_json()["data"]

    # 含特殊引号的 idempotency_key 依靠 IdempotencyRecord 精准拦截重复入库
    special_key = 'recv-"quote"-\\key-1'
    rec_payload = {
        "tracking_no": "SF-PO-MRG-1",
        "idempotency_key": special_key,
        "items": [
            {
                "purchase_item_id": po["items"][0]["id"],
                "inbound_qty": "5",
                "goods_name": "审计原料-MRG",
                "spec": "25kg/桶",
                "weight": "5.0000",
            }
        ],
    }
    rec1 = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json=rec_payload,
    )
    assert rec1.status_code == 200
    rec2 = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json=rec_payload,
    )
    # 同幂等键重放返回首次入库结果（同一入库单号），不重复入库
    assert rec2.status_code == 200
    assert rec2.get_json()["data"]["inbound_no"] == rec1.get_json()["data"]["inbound_no"]

    # 手动入库禁止 warehouse_id=0
    bad_inb = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": 0,
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "qty": "5",
            "purchase_price": "10.00",
        },
    )
    assert bad_inb.status_code == 422


def test_api_robustness_validation_errors_and_idempotency(client, auth_headers):
    """API 健壮性：畸形 JSON/非法日期/溢出数值/重复SKU/未授权refresh/收退款幂等键/取消单禁刷单。"""
    m = _seed_env(client, auth_headers, suffix="ROB")

    # 1. 畸形 JSON -> 422
    bad_json = client.post(
        "/api/v1/orders",
        headers={**auth_headers, "Content-Type": "application/json"},
        data="{not-valid-json",
    )
    assert bad_json.status_code == 422

    # 2. 非法 ISO 日期 & 起止倒挂 & 非法账期 -> 422 (绝不 500)
    assert client.get("/api/v1/reports/dashboard?start_date=not-a-date", headers=auth_headers).status_code == 422
    assert client.get("/api/v1/reports/sku-velocity?end_date=2026-99-99", headers=auth_headers).status_code == 422
    assert client.get("/api/v1/orders/sales-performance?start_date=2026-12-31&end_date=2026-01-01", headers=auth_headers).status_code == 422
    assert client.get("/api/v1/partners/follow-ups/summary?start_date=bad", headers=auth_headers).status_code == 422
    assert client.get(
        f"/api/v1/reports/customers/{m['cust_prepaid']['id']}/statement/export?period=2026-99",
        headers=auth_headers,
    ).status_code == 422

    # 3. 溢出数值 & 超精度数量 -> 422
    assert client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit_price": "1e30"}],
        },
    ).status_code == 422
    assert client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1.123456", "unit_price": "10.00"}],
        },
    ).status_code == 422

    # 4. 重复 sku_code -> 409 (非 500)
    dup_sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": m["spu"]["id"],
            "sku_code": m["sku"]["sku_code"],
            "package_size": "25kg/桶",
            "base_unit": "kg",
        },
    )
    assert dup_sku.status_code == 409

    # 5. 未授权 /auth/refresh 返回统一 401 封装
    unauth_refresh = client.post("/api/v1/auth/refresh")
    assert unauth_refresh.status_code == 401
    body = unauth_refresh.get_json()
    assert body["code"] == 40100
    assert "message" in body

    # 6. 收款/退款幂等键重放与冲突拦截 + 已取消订单禁止登记刷单费用
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": False,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    p1 = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "100.00", "idempotency_key": "idem-pay-1"},
    )
    assert p1.status_code == 201
    p2 = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "100.00", "idempotency_key": "idem-pay-1"},
    )
    assert p2.status_code == 201
    assert p2.get_json()["data"]["id"] == p1.get_json()["data"]["id"]
    p_conflict = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "50.00", "idempotency_key": "idem-pay-1"},
    )
    assert p_conflict.status_code == 409

    r1 = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "50.00", "idempotency_key": "idem-ref-1"},
    )
    assert r1.status_code == 201
    r2 = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "50.00", "idempotency_key": "idem-ref-1"},
    )
    assert r2.status_code == 201
    assert r2.get_json()["data"]["id"] == r1.get_json()["data"]["id"]

    # 已取消订单禁止登记刷单费用
    o_cancel = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust_prepaid"]["id"],
            "paid": False,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "50.00"}],
        },
    ).get_json()["data"]
    assert client.patch(f"/api/v1/orders/{o_cancel['id']}/cancel", headers=auth_headers).status_code == 200
    assert client.post(
        "/api/v1/orders/brush-costs",
        headers=auth_headers,
        json={"order_id": o_cancel["id"], "principal_amount": "50.00", "commission_amount": "5.00"},
    ).status_code == 400
