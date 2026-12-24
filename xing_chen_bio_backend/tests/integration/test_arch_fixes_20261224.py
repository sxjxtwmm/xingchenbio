"""Regression tests for Wave 1 architecture alignment backend contracts & security guards."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal


def _setup_basics(client, auth_headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "架构回归主体有限公司", "taxpayer_type": "GENERAL"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "架构测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "ARCH-WH", "warehouse_name": "架构测试仓"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "架构测试原料"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu["id"], "package_size": "1kg/袋", "sku_code": "ARCH-SKU-01"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "ARCH-SUP", "supplier_name": "架构供应商"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "架构月结客户",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "100000.00",
        },
    ).get_json()["data"]
    return ent, shop, wh, sku, sup, cust


def test_inventory_batch_flags_pagination_and_exclude_expired_summary(client, auth_headers, app):
    from app.extensions import db
    from app.models.inventory import InventoryBatch

    _, _, wh, sku, sup, _ = _setup_basics(client, auth_headers)
    yesterday = date.today() - timedelta(days=1)
    next_year = (date.today() + timedelta(days=365)).isoformat()

    # Inbound two valid batches, then age BATCH-EXP-1 past its expiry date
    r1 = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "BATCH-EXP-1",
            "expire_date": next_year,
            "purchase_price": "100.00",
            "qty": "10",
        },
    )
    assert r1.status_code == 201
    b1_id = r1.get_json()["data"]["id"]
    with app.app_context():
        b1 = db.session.get(InventoryBatch, b1_id)
        assert b1 is not None
        b1.expire_date = yesterday
        db.session.commit()

    r2 = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "BATCH-FRESH-1",
            "expire_date": next_year,
            "purchase_price": "100.00",
            "qty": "5",
        },
    )
    assert r2.status_code == 201

    # Paginated batches return server-authoritative is_expired / is_quarantined
    paged = client.get(
        f"/api/v1/inventory/batches?warehouse_id={wh['id']}&page=1&page_size=1&in_stock_only=1",
        headers=auth_headers,
    ).get_json()["data"]
    assert paged["pagination"]["total"] == 2
    assert len(paged["items"]) == 1

    all_b = client.get(
        f"/api/v1/inventory/batches?warehouse_id={wh['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    by_no = {b["batch_no"]: b for b in all_b}
    assert by_no["BATCH-EXP-1"]["is_expired"] is True
    assert by_no["BATCH-FRESH-1"]["is_expired"] is False

    # Summary with exclude_expired=1 only counts fresh batch (5kg)
    sum_all = client.get(
        f"/api/v1/inventory/summary?warehouse_id={wh['id']}",
        headers=auth_headers,
    ).get_json()["data"]
    sum_fresh = client.get(
        f"/api/v1/inventory/summary?warehouse_id={wh['id']}&exclude_expired=1",
        headers=auth_headers,
    ).get_json()["data"]
    row_all = next(x for x in sum_all if x["sku_id"] == sku["id"])
    row_fresh = next(x for x in sum_fresh if x["sku_id"] == sku["id"])
    assert Decimal(row_all["available_qty"]) == Decimal("15")
    assert Decimal(row_fresh["available_qty"]) == Decimal("5")

    # Paginated logs
    logs_page = client.get(
        f"/api/v1/inventory/logs?warehouse_id={wh['id']}&page=1&page_size=1",
        headers=auth_headers,
    ).get_json()["data"]
    assert logs_page["pagination"]["total"] >= 2
    assert len(logs_page["items"]) == 1


def test_order_detail_ledger_fields_and_statement_guards(client, auth_headers):
    _, shop, wh, sku, sup, cust = _setup_basics(client, auth_headers)
    # Stock SKU in wh
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": "BATCH-LEDGER-1",
            "expire_date": (date.today() + timedelta(days=180)).isoformat(),
            "purchase_price": "50.00",
            "qty": "20",
        },
    )
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": sku["id"], "quantity": "10", "unit_price": "100.00"}],
        },
    ).get_json()["data"]

    # Order detail includes authoritative ledger fields + warehouse_stock_sku_ids + ship_payment_risk_mode
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(detail["receivable_amount"]) == Decimal("1000.00")
    assert Decimal(detail["unpaid_amount"]) == Decimal("1000.00")
    assert Decimal(detail["cash_refundable_amount"]) == Decimal("0.00")
    assert sku["id"] in detail["warehouse_stock_sku_ids"]
    assert detail["ship_payment_risk_mode"] in {"audit", "block", "off"}

    # Generate monthly statement (DRAFT) with custom remark
    period = date.today().strftime("%Y-%m")
    gen = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": period, "customer_id": cust["id"], "remark": "三月特别备注关键词"},
    )
    assert gen.status_code == 201
    st = gen.get_json()["data"]["statements"][0]

    # Keyword search matches statement remark + live_unpaid_amount present
    listed = client.get(
        "/api/v1/orders/statements?keyword=三月特别备注",
        headers=auth_headers,
    ).get_json()["data"]
    assert len(listed["items"]) == 1
    assert Decimal(listed["items"][0]["live_unpaid_amount"]) == Decimal("1000.00")

    # Settling an unconfirmed DRAFT statement is blocked
    bad_settle = client.post(
        f"/api/v1/orders/statements/{st['id']}/settle",
        headers=auth_headers,
        json={"pay_amount": "100.00", "pay_method": "BANK"},
    )
    assert bad_settle.status_code == 400


def test_purchase_summary_cross_shop_scope_followup_range_and_audit_enrichment(client, auth_headers):
    _, shop, wh, sku, sup, cust = _setup_basics(client, auth_headers)

    # Create a purchase order -> GET /purchases returns global summary
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "warehouse_id": wh["id"],
            "items": [{"sku_id": sku["id"], "quantity": "10", "unit_price": "20.00"}],
        },
    )
    assert po.status_code == 201
    po_list = client.get("/api/v1/purchases?status=3", headers=auth_headers).get_json()["data"]
    assert po_list["items"] == []
    assert po_list["summary"]["pending_count"] >= 1
    assert Decimal(po_list["summary"]["total_amount"]) >= Decimal("200.00")

    # Follow-up summary rejects date spans > 366 days
    bad_range = client.get(
        "/api/v1/partners/follow-ups/summary?start_date=2024-01-01&end_date=2025-12-31",
        headers=auth_headers,
    )
    assert bad_range.status_code == 422

    # Sales (SELF scope) cannot call cross-shop-stats
    roles = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next(r for r in roles if r["role_code"] == "sales")
    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "受限销售",
            "gender": "男",
            "id_card": "310101199701011234",
            "phone": "13800138888",
            "address": "测试地址",
        },
    ).get_json()["data"]
    client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "arch_sales_self",
            "password": "Password123!",
            "employee_id": emp["id"],
            "data_scope": "SELF",
            "role_ids": [sales_role["id"]],
        },
    )
    s_tok = client.post(
        "/api/v1/auth/login",
        json={"username": "arch_sales_self", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    s_headers = {"Authorization": f"Bearer {s_tok}"}
    cross_resp = client.get(
        f"/api/v1/partners/customers/{cust['id']}/cross-shop-stats",
        headers=s_headers,
    )
    assert cross_resp.status_code == 403

    # Audit logs enrich operator_name and support exact action filter
    logs = client.get(
        "/api/v1/auth/audit-logs?action=login",
        headers=auth_headers,
    ).get_json()["data"]["items"]
    assert len(logs) >= 1
    assert "operator_name" in logs[0]
    assert "operator_username" in logs[0]

    # Users list includes server-computed is_locked
    users = client.get("/api/v1/auth/users", headers=auth_headers).get_json()["data"]
    assert all(isinstance(u["is_locked"], bool) for u in users)
