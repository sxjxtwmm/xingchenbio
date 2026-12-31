"""Integration tests verifying the 4 backend-authoritative business rules moved off the frontend:

1. Purchase order creation: authoritative SKU unit conversion (g/kg/aux_unit) & SupplierQuote pricing.
2. Sales order creation: authoritative markup pricing with unit cost scaling & below-cost RBAC guard.
3. Purchase receive & direct inventory inbound: authoritative weight unit (g <-> kg) normalization.
4. Server-issued idempotency tokens, `X-Idempotency-Key` header, auto-fingerprint dedup, and strict mode.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import json

from sqlalchemy import select

from app.extensions import db
from app.models.auth import AuditLog


def _seed_env(client, auth_headers, suffix: str = "BA"):
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": f"WH-{suffix}", "warehouse_name": f"主仓-{suffix}"},
    ).get_json()["data"]
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": f"主体-{suffix}"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": f"门店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": f"SUP-{suffix}", "supplier_name": f"供应商-{suffix}"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": f"客户-{suffix}",
            "phone": "13800008888",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": f"人参皂苷-{suffix}"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "25kg/桶",
            "sku_code": f"SKU-{suffix}",
            "base_unit": "kg",
            "aux_unit": "桶",
            "unit_conversion": "25.0000",
        },
    ).get_json()["data"]
    return {"wh": wh, "shop": shop, "sup": sup, "cust": cust, "spu": spu, "sku": sku}


def test_purchase_order_backend_unit_conversion_and_quote_pricing(client, auth_headers):
    """项1：采购下单由后端权威执行单位换算（g/辅助单位->基准单位）与关联报价定价。"""
    m = _seed_env(client, auth_headers, suffix="PO1")
    quote = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "sku_id": m["sku"]["id"],
            "quote_price": "200.0000",
            "tax_included": 1,
        },
    ).get_json()["data"]

    # 1a. 500 g + quote_id（不传 total_price/unit_price）-> 后端换算 0.5000 kg，单价 200.0000，总价 100.00
    po_g = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quote_id": quote["id"], "quantity": "500", "unit": "g"}],
        },
    )
    assert po_g.status_code == 201, po_g.get_json()
    d_g = po_g.get_json()["data"]
    assert Decimal(d_g["items"][0]["quantity"]) == Decimal("0.5000")
    assert Decimal(d_g["items"][0]["unit_price"]) == Decimal("200.0000")
    assert Decimal(d_g["items"][0]["total_price"]) == Decimal("100.00")
    assert Decimal(d_g["total_amount"]) == Decimal("100.00")

    # 1b. 辅助单位 2 桶（1桶=25kg）+ quote_id -> 50.0000 kg，总价 10000.00
    po_aux = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quote_id": quote["id"], "quantity": "2", "unit": "桶"}],
        },
    )
    assert po_aux.status_code == 201
    d_aux = po_aux.get_json()["data"]
    assert Decimal(d_aux["items"][0]["quantity"]) == Decimal("50.0000")
    assert Decimal(d_aux["items"][0]["unit_price"]) == Decimal("200.0000")
    assert Decimal(d_aux["items"][0]["total_price"]) == Decimal("10000.00")

    # 1c. 手动议价覆盖 total_price（500 g 谈成 ¥120）-> 后端换算 0.5000 kg，倒推基准单价 ¥240.0000/kg
    po_override = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quote_id": quote["id"],
                    "quantity": "500",
                    "unit": "g",
                    "total_price": "120.00",
                }
            ],
        },
    )
    assert po_override.status_code == 201
    d_ov = po_override.get_json()["data"]
    assert Decimal(d_ov["items"][0]["quantity"]) == Decimal("0.5000")
    assert Decimal(d_ov["items"][0]["unit_price"]) == Decimal("240.0000")
    assert Decimal(d_ov["items"][0]["total_price"]) == Decimal("120.00")

    # 1d. 按录入单位传单价（500 g @ ¥0.30/g）-> 后端换算 0.5000 kg，总价 ¥150.00，基准单价 ¥300.0000/kg
    po_up = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "500",
                    "unit": "g",
                    "unit_price": "0.3000",
                }
            ],
        },
    )
    assert po_up.status_code == 201
    d_up = po_up.get_json()["data"]
    assert Decimal(d_up["items"][0]["quantity"]) == Decimal("0.5000")
    assert Decimal(d_up["items"][0]["unit_price"]) == Decimal("300.0000")
    assert Decimal(d_up["items"][0]["total_price"]) == Decimal("150.00")

    # 1e. 跨量纲单位 ml 下单 kg SKU -> 400 拦截
    po_bad_unit = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "500", "unit": "ml", "total_price": "100.00"}],
        },
    )
    assert po_bad_unit.status_code == 400

    # 1f. 既无价格也无报价 -> 422 拦截
    po_no_price = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg"}],
        },
    )
    assert po_no_price.status_code == 422


def test_sales_order_backend_markup_pricing_and_below_cost_guard(client, auth_headers):
    """项2：销售下单后端权威按单位折算底价并计算加价单价；普通业务员低于成本价被后端拦截，管理员可放行并审计。"""
    m = _seed_env(client, auth_headers, suffix="ORD2")
    exp = (date.today() + timedelta(days=180)).isoformat()

    # 入库建立权威成本底价：¥200.0000 / kg（折合 ¥0.2000 / g）
    assert client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "batch_no": "LOT-COST-200",
            "qty": "10.0000",
            "purchase_price": "200.0000",
            "expire_date": exp,
        },
    ).status_code == 201

    # 创建普通销售账号（仅有 sales 角色，无 finance:write，非超级管理员）
    assert client.post("/api/v1/auth/roles/seed-presets", headers=auth_headers).status_code == 200
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "测试销售",
            "phone": "13911112222",
            "gender": "男",
            "id_card": "310101199501011234",
            "address": "上海市浦东新区",
        },
    ).get_json()["data"]
    user = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_pricing_1",
            "password": "Password123!",
            "employee_id": emp["id"],
            "data_scope": "COMPANY",
        },
    ).get_json()["data"]
    assert client.post(
        f"/api/v1/auth/users/{user['id']}/roles",
        headers=auth_headers,
        json={"ids": [sales_role["id"]]},
    ).status_code == 200
    sales_tok = client.post(
        "/api/v1/auth/login",
        json={ "username": "sales_pricing_1", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    sales_headers = {"Authorization": f"Bearer {sales_tok}"}

    # 2a. 销售走加价模式（500 g + markup_amount=0.05，不传 unit_price）-> 后端算出 ¥0.2500/g，总额 ¥125.00
    ok_markup = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "500", "unit": "g", "markup_amount": "0.0500"}],
        },
    )
    assert ok_markup.status_code == 201, ok_markup.get_json()
    d_ok = ok_markup.get_json()["data"]
    assert Decimal(d_ok["items"][0]["unit_price"]) == Decimal("0.2500")
    assert Decimal(d_ok["pay_amount"]) == Decimal("125.00")

    # 2b. 销售直接填低于折算成本底价（¥0.15/g < ¥0.20/g）-> 后端拦截 400
    low_direct = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "500", "unit": "g", "unit_price": "0.1500"}],
        },
    )
    assert low_direct.status_code == 400
    assert "低于当前成本底价" in low_direct.get_json()["message"]

    # 2c. 销售填负加价（markup_amount=-0.05 -> ¥0.15/g < ¥0.20/g）-> 同样被后端拦截 400
    low_markup = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "500", "unit": "g", "markup_amount": "-0.0500"}],
        },
    )
    assert low_markup.status_code == 400
    assert "低于当前成本底价" in low_markup.get_json()["message"]

    # 2d. 管理员特批低于成本价下单 -> 放行 201，并在审计日志中留痕 below_cost_items
    admin_override = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "500", "unit": "g", "unit_price": "0.1500"}],
        },
    )
    assert admin_override.status_code == 201
    override_id = admin_override.get_json()["data"]["id"]
    audit = db.session.scalars(
        select(AuditLog).where(
            AuditLog.module == "order",
            AuditLog.action == "create",
            AuditLog.biz_id == str(override_id),
        )
    ).first()
    assert audit is not None
    detail = json.loads(audit.detail_json or "{}")
    assert len(detail.get("below_cost_items", [])) == 1
    assert Decimal(detail["below_cost_items"][0]["scaled_cost"]) == Decimal("0.2000")

    sales_brush = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "order_type": "BRUSH",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "0.0000"}],
        },
    )
    assert sales_brush.status_code == 403

    brush_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "order_type": "BRUSH",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "0.0000"}],
        },
    )
    assert brush_order.status_code == 201


def test_purchase_receive_and_inbound_backend_weight_normalization(client, auth_headers):
    """项3：采购入库与直接入库的重量由后端根据 weight_unit（g/kg）权威换算为 kg 落库。"""
    m = _seed_env(client, auth_headers, suffix="WT3")
    exp = (date.today() + timedelta(days=180)).isoformat()

    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "5", "unit": "kg", "total_price": "1000.00"}],
        },
    ).get_json()["data"]
    po_item_id = po["items"][0]["id"]

    # 3a. 采购入库填 500 g -> 后端换算为 0.5000 kg 落库
    rec_g = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-WT-G-001",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "0.5",
                    "batch_no": "LOT-WT-G",
                    "goods_name": "人参皂苷",
                    "spec": "500g/袋",
                    "weight": "500",
                    "weight_unit": "g",
                    "expire_date": exp,
                }
            ],
        },
    )
    assert rec_g.status_code == 200, rec_g.get_json()
    assert Decimal(rec_g.get_json()["data"]["received_batches"][0]["weight"]) == Decimal("0.5000")

    # 3b. 不支持的重量单位 lb -> 422 拦截
    rec_bad = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-WT-BAD",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "1",
                    "goods_name": "人参皂苷",
                    "spec": "1kg/袋",
                    "weight": "2",
                    "weight_unit": "lb",
                    "expire_date": exp,
                }
            ],
        },
    )
    assert rec_bad.status_code == 422

    # 3c. 低于最小精度（0.01 g = 0.00001 kg -> 0.0000）-> 400 拦截
    rec_tiny = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-WT-TINY",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "1",
                    "goods_name": "人参皂苷",
                    "spec": "微量",
                    "weight": "0.01",
                    "weight_unit": "g",
                    "expire_date": exp,
                }
            ],
        },
    )
    assert rec_tiny.status_code == 400

    # 3d. 直接入库接口同样支持 weight_unit="g" 后端换算
    in_g = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "supplier_id": m["sup"]["id"],
            "batch_no": "LOT-DIR-WT-G",
            "qty": "0.2500",
            "purchase_price": "200.0000",
            "weight": "250",
            "weight_unit": "g",
            "expire_date": exp,
        },
    )
    assert in_g.status_code == 201
    assert Decimal(in_g.get_json()["data"]["weight"]) == Decimal("0.2500")


def test_server_idempotency_token_header_auto_dedup_and_strict_mode(app, client, auth_headers):
    """项4：服务端签发幂等令牌、X-Idempotency-Key 头支持、无键短窗指纹自动防重及严格模式校验。"""
    m = _seed_env(client, auth_headers, suffix="IDM4")
    exp = (date.today() + timedelta(days=180)).isoformat()

    # 4a. 服务端签发幂等令牌
    tok_resp = client.post(
        "/api/v1/auth/idempotency-token",
        headers=auth_headers,
        json={"biz_type": "purchase_receive"},
    )
    assert tok_resp.status_code == 200
    srv_token = tok_resp.get_json()["data"]["idempotency_key"]
    assert srv_token.startswith("srv-purchase_recei")
    assert len(srv_token) <= 64

    # 4b. 采购入库使用服务端令牌（通过 X-Idempotency-Key 头传入），首次成功；同键重放返回首次结果 200
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "total_price": "2000.00"}],
        },
    ).get_json()["data"]
    recv_body = {
        "tracking_no": "SF-IDM-01",
        "items": [
            {
                "purchase_item_id": po["items"][0]["id"],
                "inbound_qty": "2",
                "goods_name": "人参皂苷",
                "spec": "2kg/桶",
                "weight": "2000",
                "weight_unit": "g",
                "expire_date": exp,
            }
        ],
    }
    h_with_key = {**auth_headers, "X-Idempotency-Key": srv_token}
    first_recv = client.post(f"/api/v1/purchases/{po['id']}/receive", headers=h_with_key, json=recv_body)
    assert first_recv.status_code == 200
    replay_recv = client.post(f"/api/v1/purchases/{po['id']}/receive", headers=h_with_key, json=recv_body)
    assert replay_recv.status_code == 200
    # 幂等重放返回同一张入库单，不重复入库
    assert replay_recv.get_json()["data"]["inbound_no"] == first_recv.get_json()["data"]["inbound_no"]

    # 4c. 销售收款通过 X-Idempotency-Key 头幂等返回同一笔流水（不重复扣账）
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "5", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    pay_tok = client.post(
        "/api/v1/auth/idempotency-token",
        headers=auth_headers,
        json={"biz_type": "order_payment"},
    ).get_json()["data"]["idempotency_key"]
    p1 = client.post(
        "/api/v1/orders/payments",
        headers={**auth_headers, "X-Idempotency-Key": pay_tok},
        json={"order_id": order["id"], "pay_amount": "200.00"},
    )
    p2 = client.post(
        "/api/v1/orders/payments",
        headers={**auth_headers, "X-Idempotency-Key": pay_tok},
        json={"order_id": order["id"], "pay_amount": "200.00"},
    )
    assert p1.status_code == 201 and p2.status_code == 201
    assert p1.get_json()["data"]["id"] == p2.get_json()["data"]["id"]

    # 4d. 外部调用方不传 idempotency_key 且不传 third_party_no 时，短时间内重复提交同内容被服务端自动指纹防重拦截 409
    auto1 = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "150.00"},
    )
    assert auto1.status_code == 201
    auto2 = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "150.00"},
    )
    assert auto2.status_code == 409
    assert "自动拦截防重" in auto2.get_json()["message"]

    # 4e. 开启 REQUIRE_IDEMPOTENCY_KEY 严格模式时，无幂等键直接拒绝 400
    prev_strict = app.config.get("REQUIRE_IDEMPOTENCY_KEY", False)
    app.config["REQUIRE_IDEMPOTENCY_KEY"] = True
    try:
        strict_resp = client.post(
            "/api/v1/orders/payments",
            headers=auth_headers,
            json={"order_id": order["id"], "pay_amount": "100.00"},
        )
        assert strict_resp.status_code == 400
        assert "缺少幂等键" in strict_resp.get_json()["message"]
    finally:
        app.config["REQUIRE_IDEMPOTENCY_KEY"] = prev_strict
