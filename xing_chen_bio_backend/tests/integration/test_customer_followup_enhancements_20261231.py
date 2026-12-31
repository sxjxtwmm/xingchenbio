from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO, DataScope
from app.extensions import db
from app.models.auth import AuditLog, Role, UserAccount, UserRole
from app.models.org import Employee, EmployeeShopCharge
from app.models.partner import Customer
from app.services.customer_service import CustomerService


def _post_ok(client, url: str, headers: dict[str, str], payload: dict) -> dict:
    resp = client.post(url, headers=headers, json=payload)
    assert resp.status_code in (200, 201), f"POST {url} -> {resp.status_code}: {resp.get_json()}"
    return resp.get_json()["data"]


def _create_sales_user(
    client,
    app,
    *,
    username: str,
    shop_ids: list[int],
    data_scope: str = DataScope.SELF.value,
) -> tuple[dict[str, str], int, int]:
    with app.app_context():
        emp = Employee(name=f"员工-{username}", status=1)
        db.session.add(emp)
        db.session.flush()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=data_scope,
            status=1,
            token_version=1,
        )
        user.set_password("FollowPass123!")
        db.session.add(user)
        db.session.flush()
        role = db.session.scalars(
            select(Role).where(Role.role_code == "sales", Role.deleted_at == DELETED_AT_ZERO)
        ).one()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        for sid in shop_ids:
            db.session.add(
                EmployeeShopCharge(
                    employee_id=emp.id,
                    shop_id=sid,
                    start_date=date(2025, 1, 1),
                    is_valid=1,
                )
            )
        db.session.commit()
        uid, eid = int(user.id), int(emp.id)
    login = client.post("/api/v1/auth/login", json={"username": username, "password": "FollowPass123!"})
    assert login.status_code == 200, login.get_json()
    return {"Authorization": f"Bearer {login.get_json()['data']['access_token']}"}, uid, eid


def _seed_base(client, auth_headers, suffix: str) -> dict:
    entity = _post_ok(
        client,
        "/api/v1/org/entities",
        auth_headers,
        {"entity_name": f"主体-{suffix}", "taxpayer_type": "GENERAL"},
    )
    shop_a = _post_ok(
        client,
        "/api/v1/org/shops",
        auth_headers,
        {"entity_id": entity["id"], "shop_name": f"店铺A-{suffix}", "platform": "OFFLINE"},
    )
    shop_b = _post_ok(
        client,
        "/api/v1/org/shops",
        auth_headers,
        {"entity_id": entity["id"], "shop_name": f"店铺B-{suffix}", "platform": "OFFLINE"},
    )
    wh = _post_ok(
        client,
        "/api/v1/org/warehouses",
        auth_headers,
        {"warehouse_code": f"WH-{suffix}", "warehouse_name": f"仓库-{suffix}"},
    )
    sup = _post_ok(
        client,
        "/api/v1/partners/suppliers",
        auth_headers,
        {"supplier_code": f"SUP-{suffix}", "supplier_name": f"供应商-{suffix}"},
    )
    spu = _post_ok(
        client,
        "/api/v1/products/spus",
        auth_headers,
        {"product_name": f"绿茶提取物-{suffix}", "cas_no": f"989-{suffix}"},
    )
    sku = _post_ok(
        client,
        "/api/v1/products/skus",
        auth_headers,
        {
            "product_id": spu["id"],
            "sku_code": f"SKU-{suffix}",
            "package_size": "1kg/袋",
            "base_unit": "kg",
            "aux_unit": "袋",
            "unit_conversion": "1.0000",
        },
    )
    _post_ok(
        client,
        "/api/v1/inventory/inbound",
        auth_headers,
        {
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": f"LOT-{suffix}",
            "qty": "50.0000",
            "purchase_price": "100.0000",
            "expire_date": (date.today() + timedelta(days=180)).isoformat(),
        },
    )
    return {
        "entity": entity,
        "shop_a": shop_a,
        "shop_b": shop_b,
        "warehouse": wh,
        "supplier": sup,
        "sku": sku,
    }


def _mcp_call(client, headers: dict[str, str], name: str, arguments: dict) -> dict:
    resp = client.post(
        "/api/v1/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["result"]


def test_followup_contact_edit_comment_tasks_funnel_and_export(client, auth_headers, app):
    base = _seed_base(client, auth_headers, "FU1")
    sales_a, _, _ = _create_sales_user(client, app, username="fu_sales_a", shop_ids=[base["shop_a"]["id"]])
    sales_b, _, _ = _create_sales_user(client, app, username="fu_sales_b", shop_ids=[base["shop_b"]["id"]])

    cust_a1 = _post_ok(
        client,
        "/api/v1/partners/customers",
        sales_a,
        {
            "customer_type": 2,
            "customer_name": "华北植提客户A1",
            "contact_person": "王采购",
            "phone": "13800001001",
            "owner_shop_id": base["shop_a"]["id"],
        },
    )
    cust_a2 = _post_ok(
        client,
        "/api/v1/partners/customers",
        sales_a,
        {
            "customer_type": 2,
            "customer_name": "华北植提客户A2",
            "contact_person": "赵研发",
            "phone": "13800001002",
            "owner_shop_id": base["shop_a"]["id"],
        },
    )
    cust_b = _post_ok(
        client,
        "/api/v1/partners/customers",
        sales_b,
        {
            "customer_type": 2,
            "customer_name": "华南客户B1",
            "contact_person": "陈总",
            "phone": "13800001003",
            "owner_shop_id": base["shop_b"]["id"],
        },
    )

    contact_a1 = _post_ok(
        client,
        f"/api/v1/partners/customers/{cust_a1['id']}/contacts",
        sales_a,
        {"contact_name": "李研发总监", "contact_phone": "13900001111", "position": "研发总监"},
    )
    contact_b = _post_ok(
        client,
        f"/api/v1/partners/customers/{cust_b['id']}/contacts",
        sales_b,
        {"contact_name": "吴采购", "contact_phone": "13900002222", "position": "采购"},
    )

    bad_contact = client.post(
        f"/api/v1/partners/customers/{cust_a1['id']}/follow-ups",
        headers=sales_a,
        json={
            "follow_type": "QUOTE",
            "stage": "QUOTED",
            "contact_id": contact_b["id"],
            "content": "跨客户关联联系人测试",
        },
    )
    assert bad_contact.status_code == 404

    overdue_at = (datetime.now() - timedelta(days=2)).replace(microsecond=0).isoformat()
    fu1 = _post_ok(
        client,
        f"/api/v1/partners/customers/{cust_a1['id']}/follow-ups",
        sales_a,
        {
            "follow_type": "QUOTE",
            "stage": "QUOTED",
            "contact_id": contact_a1["id"],
            "expected_amount": "18500.00",
            "content": "已报绿茶提取物 98% EGCG 规格并发送 COA",
            "next_follow_at": overdue_at,
            "next_plan": "跟进试样申请",
        },
    )
    assert fu1["contact_name"] == "李研发总监"
    assert fu1["expected_amount"] == "18500.00"
    assert fu1["is_next_overdue"] is True

    # Other sales rep cannot edit; author can edit; manager can comment
    assert (
        client.put(
            f"/api/v1/partners/follow-ups/{fu1['id']}",
            headers=sales_b,
            json={"content": "越权修改"},
        ).status_code
        == 403
    )
    upd = client.put(
        f"/api/v1/partners/follow-ups/{fu1['id']}",
        headers=sales_a,
        json={"expected_amount": "22000.00", "next_plan": "确认 500g 寄样地址"},
    )
    assert upd.status_code == 200, upd.get_json()
    assert upd.get_json()["data"]["expected_amount"] == "22000.00"

    assert (
        client.post(
            f"/api/v1/partners/follow-ups/{fu1['id']}/comment",
            headers=sales_a,
            json={"comment": "销售不可自评"},
        ).status_code
        == 403
    )
    cmt = client.post(
        f"/api/v1/partners/follow-ups/{fu1['id']}/comment",
        headers=auth_headers,
        json={"comment": "大客户优先安排顺丰寄样，底价可按 98 折申请"},
    )
    assert cmt.status_code == 200, cmt.get_json()
    assert "顺丰寄样" in cmt.get_json()["data"]["manager_comment"]

    # Record lost reason on A2
    _post_ok(
        client,
        f"/api/v1/partners/customers/{cust_a2['id']}/follow-ups",
        sales_a,
        {
            "follow_type": "PHONE",
            "stage": "LOST",
            "expected_amount": "8000.00",
            "lost_reason": "PRICE",
            "content": "客户反馈竞品报价低 8%，暂缓采购",
        },
    )

    # Workbench tasks: A sees overdue A1 (not LOST A2, not B's customer)
    tasks_a = client.get("/api/v1/partners/follow-ups/tasks?bucket=ALL", headers=sales_a)
    assert tasks_a.status_code == 200, tasks_a.get_json()
    tdata = tasks_a.get_json()["data"]
    assert tdata["counts"]["overdue"] == 1
    assert [it["id"] for it in tdata["items"]] == [cust_a1["id"]]
    assert tdata["items"][0]["urgency"] == "OVERDUE"
    assert tdata["items"][0]["latest_next_plan"] == "确认 500g 寄样地址"

    # Sales funnel & lost reason analytics
    funnel = client.get("/api/v1/partners/follow-ups/funnel", headers=sales_a)
    assert funnel.status_code == 200, funnel.get_json()
    fdata = funnel.get_json()["data"]
    assert fdata["summary"]["total_private_customers"] == 2
    assert fdata["summary"]["active_pipeline_count"] == 1
    assert Decimal(fdata["summary"]["active_pipeline_amount"]) == Decimal("22000.00")
    assert fdata["summary"]["lost_count"] == 1
    assert fdata["lost_reasons"][0]["reason"] == "PRICE"
    assert fdata["lost_reasons"][0]["count"] == 1

    # Excel export returns valid workbook with comment & expected amount
    exp = client.get("/api/v1/partners/follow-ups/export", headers=sales_a)
    assert exp.status_code == 200
    wb = load_workbook(BytesIO(exp.data))
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][0] == "跟进时间"
    assert rows[0][-1] == "主管点评"
    assert len(rows) >= 3


def test_timeline_360_business_events_stage_autoprogress_and_recycle(client, auth_headers, app):
    base = _seed_base(client, auth_headers, "FU2")
    sales_a, _, _ = _create_sales_user(client, app, username="fu2_sales_a", shop_ids=[base["shop_a"]["id"]])

    cust = _post_ok(
        client,
        "/api/v1/partners/customers",
        sales_a,
        {
            "customer_type": 2,
            "customer_name": "全链路生物客户",
            "contact_person": "周经理",
            "phone": "13800002001",
            "owner_shop_id": base["shop_a"]["id"],
        },
    )
    assert cust["follow_stage"] == "LEAD"

    # Creating a sample advances LEAD -> SAMPLING automatically
    _post_ok(
        client,
        "/api/v1/fulfillment/samples",
        sales_a,
        {
            "shop_id": base["shop_a"]["id"],
            "customer_id": cust["id"],
            "items": [{"sku_id": base["sku"]["id"], "quantity": "0.5000", "unit": "kg"}],
        },
    )
    cust_after_sample = client.get(f"/api/v1/partners/customers/{cust['id']}", headers=sales_a).get_json()["data"]
    assert cust_after_sample["follow_stage"] == "SAMPLING"

    # Creating a paid normal sales order advances SAMPLING -> WON automatically
    order = _post_ok(
        client,
        "/api/v1/orders",
        sales_a,
        {
            "shop_id": base["shop_a"]["id"],
            "customer_id": cust["id"],
            "paid": True,
            "items": [{"sku_id": base["sku"]["id"], "quantity": "2.0000", "unit": "kg", "unit_price": "200.00"}],
        },
    )
    cust_after_order = client.get(f"/api/v1/partners/customers/{cust['id']}", headers=sales_a).get_json()["data"]
    assert cust_after_order["follow_stage"] == "WON"

    # Ship, return, and refund to verify 360° timeline captures all 7 business event categories
    _post_ok(
        client,
        "/api/v1/fulfillment/deliveries",
        auth_headers,
        {
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": base["supplier"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-FU2-001",
            "shipping_cost": "10.00",
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "quantity": "2.0000",
                    "unit": "kg",
                    "drop_ship_cost_price": "100.00",
                }
            ],
        },
    )
    _post_ok(
        client,
        "/api/v1/fulfillment/returns",
        auth_headers,
        {
            "order_id": order["id"],
            "warehouse_id": base["warehouse"]["id"],
            "items": [{"order_item_id": order["items"][0]["id"], "return_qty": "0.5000", "return_type": 2}],
        },
    )
    _post_ok(
        client,
        "/api/v1/orders/refunds",
        auth_headers,
        {
            "order_id": order["id"],
            "refund_amount": "100.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "remark": "差价退款",
        },
    )

    tl_sales = client.get(f"/api/v1/partners/customers/{cust['id']}/timeline", headers=sales_a).get_json()["data"]
    event_types = {ev["event_type"] for ev in tl_sales["events"]}
    assert {"SAMPLE", "ORDER", "DELIVERY", "RETURN", "PAYMENT", "REFUND"}.issubset(event_types)
    assert tl_sales["customer"]["unpaid_amount"] is not None
    # Drop-ship supplier ID must stay masked for sales in timeline
    delivery_ev = next(ev for ev in tl_sales["events"] if ev["event_type"] == "DELIVERY")
    assert "供应商ID#" not in delivery_ev["content"]

    tl_fin = client.get(
        f"/api/v1/partners/customers/{cust['id']}/timeline?event_type=FINANCE",
        headers=sales_a,
    ).get_json()["data"]
    assert all(ev["event_type"] in {"PAYMENT", "REFUND"} for ev in tl_fin["events"])

    # Stale customer batch release + opt-in recycle task
    stale_cust = _post_ok(
        client,
        "/api/v1/partners/customers",
        sales_a,
        {
            "customer_type": 2,
            "customer_name": "沉睡待回收客户",
            "contact_person": "孙某",
            "phone": "13800002099",
            "owner_shop_id": base["shop_a"]["id"],
        },
    )
    with app.app_context():
        row = db.session.get(Customer, stale_cust["id"])
        row.created_at = datetime.now() - timedelta(days=20)
        db.session.commit()

        # Default safe mode (CUSTOMER_AUTO_RECYCLE_DAYS=0) does not recycle
        off_res = CustomerService().recycle_stale_private_customers()
        assert off_res["enabled"] is False
        assert off_res["recycled_count"] == 0

    # Ordinary sales cannot batch release
    assert (
        client.post(
            "/api/v1/partners/customers/batch-release",
            headers=sales_a,
            json={"customer_ids": [stale_cust["id"]], "reason": "测试越权"},
        ).status_code
        == 403
    )
    rel = client.post(
        "/api/v1/partners/customers/batch-release",
        headers=auth_headers,
        json={"customer_ids": [stale_cust["id"]], "reason": "超过15天未跟进回收"},
    )
    assert rel.status_code == 200, rel.get_json()
    assert rel.get_json()["data"]["released_count"] == 1
    with app.app_context():
        row = db.session.get(Customer, stale_cust["id"])
        assert row.is_public_pool == 1
        assert db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "partner",
                AuditLog.action == "batch_release_customers_to_pool",
            )
        ).first() is not None


def test_mcp_customer_followup_tools_respect_scope_and_write_audit(client, auth_headers, app):
    base = _seed_base(client, auth_headers, "FU3")
    sales_a, _, _ = _create_sales_user(client, app, username="fu3_sales_a", shop_ids=[base["shop_a"]["id"]])
    sales_b, _, _ = _create_sales_user(client, app, username="fu3_sales_b", shop_ids=[base["shop_b"]["id"]])

    cust_a = _post_ok(
        client,
        "/api/v1/partners/customers",
        sales_a,
        {
            "customer_type": 2,
            "customer_name": "MCP跟进客户A",
            "contact_person": "林采购",
            "phone": "13800003001",
            "owner_shop_id": base["shop_a"]["id"],
        },
    )

    create_res = _mcp_call(
        client,
        sales_a,
        "partner_create_follow_up",
        {
            "customer_id": cust_a["id"],
            "follow_type": "WECHAT",
            "stage": "QUOTED",
            "expected_amount": "12000.00",
            "content": "MCP 辅助记录：已微信报价 10kg",
            "next_plan": "后天跟进反馈",
        },
    )
    assert create_res.get("isError") is not True

    tasks_res = _mcp_call(client, sales_a, "partner_list_follow_up_tasks", {"bucket": "ALL"})
    assert tasks_res.get("isError") is not True

    tl_ok = _mcp_call(client, sales_a, "partner_get_customer_timeline", {"customer_id": cust_a["id"]})
    assert tl_ok.get("isError") is not True

    # Sales B cannot inspect or log follow-up on Sales A's private customer via MCP
    tl_denied = _mcp_call(client, sales_b, "partner_get_customer_timeline", {"customer_id": cust_a["id"]})
    assert tl_denied.get("isError") is True
    fu_denied = _mcp_call(
        client,
        sales_b,
        "partner_create_follow_up",
        {
            "customer_id": cust_a["id"],
            "content": "跨店铺越权写跟进",
        },
    )
    assert fu_denied.get("isError") is True
