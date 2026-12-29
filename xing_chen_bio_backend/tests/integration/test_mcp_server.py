"""End-to-end integration tests for XingChenBio ERP MCP Server (Streamable HTTP + stdio)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
import json

from app.core.constants import DataScope, OrderPayStatus
from app.extensions import db
from app.mcp.stdio import serve_stdio
from app.models.auth import AuditLog, Role, UserAccount, UserRole
from app.models.finance import OrderPayment
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.org import Employee, EmployeeShopCharge


def _mcp_post(client, payload, *, headers: dict[str, str] | None = None):
    return client.post("/api/v1/mcp", headers=headers or {}, json=payload)


def _rpc_tool_call(
    client,
    headers: dict[str, str],
    name: str,
    arguments: dict | None = None,
    *,
    req_id: int = 1,
):
    resp = _mcp_post(
        client,
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
        headers=headers,
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert "result" in body, body
    result = body["result"]
    parsed = json.loads(result["content"][0]["text"])
    return result["isError"], parsed


def _make_role_token(
    client, app, *, role_code: str, username: str, shop_id: int | None = None
) -> tuple[str, dict[str, str], int]:
    scope_map = {
        "sales": DataScope.SELF.value,
        "shop_manager": DataScope.SHOP.value,
        "sales_manager": DataScope.COMPANY.value,
        "warehouse": DataScope.COMPANY.value,
        "finance": DataScope.COMPANY.value,
    }
    with app.app_context():
        emp = Employee(name=f"MCP-{role_code}", status=1)
        db.session.add(emp)
        db.session.flush()
        if shop_id is not None:
            db.session.add(
                EmployeeShopCharge(
                    employee_id=emp.id,
                    shop_id=shop_id,
                    start_date=date.today(),
                    is_valid=1,
                )
            )
        role = db.session.query(Role).filter(Role.role_code == role_code).one()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=scope_map[role_code],
            status=1,
            token_version=1,
        )
        user.set_password("Password123!")
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        db.session.commit()
        emp_id = emp.id

    login = client.post(
        "/api/v1/auth/login", json={"username": username, "password": "Password123!"}
    )
    assert login.status_code == 200, login.get_json()
    token = login.get_json()["data"]["access_token"]
    return token, {"Authorization": f"Bearer {token}"}, emp_id


def _seed_erp(client, auth_headers: dict[str, str], suffix: str = "M1") -> dict:
    ent = client.post(
        "/api/v1/org/entities", headers=auth_headers, json={"entity_name": f"MCP主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": f"MCP店铺-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": f"MW{suffix[:4]}", "warehouse_name": f"MCP仓-{suffix}"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": f"MSUP-{suffix}", "supplier_name": f"机密原厂-{suffix}"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": f"MCP客户-{suffix}",
            "owner_shop_id": shop["id"],
            "phone": "13800001111",
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=auth_headers, json={"product_name": f"MCP原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"MSKU-{suffix}",
            "package_size": "1kg/袋",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    near_batch = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "inbound_type": "CG",
            "inbound_no": f"CG-{suffix}-001",
            "batch_no": f"MBAT-NEAR-{suffix}",
            "qty": "5.0000",
            "purchase_price": "100.0000",
            "expire_date": (date.today() + timedelta(days=20)).isoformat(),
        },
    ).get_json()["data"]
    later_batch = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "inbound_type": "CG",
            "inbound_no": f"CG-{suffix}-002",
            "batch_no": f"MBAT-LATER-{suffix}",
            "qty": "10.0000",
            "purchase_price": "120.0000",
            "expire_date": (date.today() + timedelta(days=180)).isoformat(),
        },
    ).get_json()["data"]
    return {
        "ent": ent,
        "shop": shop,
        "wh": wh,
        "sup": sup,
        "cust": cust,
        "sku": sku,
        "near_batch": near_batch,
        "later_batch": later_batch,
    }


def test_mcp_streamable_http_protocol_lifecycle_and_security(app, client, auth_headers):
    """Streamable HTTP adheres to MCP 2025-03-26, JWT auth, Origin guard, and toggle."""
    # Unauthenticated -> 401
    r_unauth = _mcp_post(client, {"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r_unauth.status_code == 401

    # Unauthorized cross-site Origin -> 403
    r_bad_origin = _mcp_post(
        client,
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        headers={**auth_headers, "Origin": "https://evil.example.com"},
    )
    assert r_bad_origin.status_code == 403

    # GET returns 405 (stateless JSON server), DELETE returns 204
    r_get = client.get("/api/v1/mcp", headers=auth_headers)
    assert r_get.status_code == 405
    assert "POST" in r_get.headers.get("Allow", "")
    r_del = client.delete("/api/v1/mcp", headers=auth_headers)
    assert r_del.status_code == 204

    # Malformed JSON -> 400 with JSON-RPC -32700
    r_bad_json = client.post(
        "/api/v1/mcp",
        headers={**auth_headers, "Content-Type": "application/json"},
        data="{not-json",
    )
    assert r_bad_json.status_code == 400
    assert r_bad_json.get_json()["error"]["code"] == -32700

    # initialize + notifications/initialized + ping
    r_init = _mcp_post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "pytest"}},
        },
        headers=auth_headers,
    )
    assert r_init.status_code == 200
    assert r_init.headers.get("MCP-Protocol-Version") == "2025-03-26"
    init_res = r_init.get_json()["result"]
    assert init_res["serverInfo"]["name"] == "xingchenbio-erp"
    assert init_res["protocolVersion"] == "2025-03-26"

    r_notif = _mcp_post(
        client,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=auth_headers,
    )
    assert r_notif.status_code == 202
    assert r_notif.data == b""

    # Batch array: ping + resources/list + prompts/list
    r_batch = _mcp_post(
        client,
        [
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
            {"jsonrpc": "2.0", "id": 11, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 12, "method": "prompts/list"},
        ],
        headers=auth_headers,
    )
    assert r_batch.status_code == 200
    batch_items = r_batch.get_json()
    assert len(batch_items) == 3
    uris = {r["uri"] for r in batch_items[1]["result"]["resources"]}
    assert {"erp://meta/whoami", "erp://meta/enums", "erp://meta/policy"} <= uris
    prompt_names = {p["name"] for p in batch_items[2]["result"]["prompts"]}
    assert {"daily_inventory_expiry_check", "order_fulfillment_audit"} <= prompt_names

    # Read policy resource & render prompt
    r_res = _mcp_post(
        client,
        {"jsonrpc": "2.0", "id": 13, "method": "resources/read", "params": {"uri": "erp://meta/policy"}},
        headers=auth_headers,
    )
    policy = json.loads(r_res.get_json()["result"]["contents"][0]["text"])
    assert "ship_order" in policy["blocked_high_risk_operations"]
    assert "approve_refund" in policy["blocked_high_risk_operations"]

    r_prompt = _mcp_post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 14,
            "method": "prompts/get",
            "params": {"name": "order_fulfillment_audit", "arguments": {"order_id": "42"}},
        },
        headers=auth_headers,
    )
    assert "order_id=42" in r_prompt.get_json()["result"]["messages"][0]["content"]["text"]

    # MCP_ENABLED=False disables endpoint with 404
    app.config["MCP_ENABLED"] = False
    try:
        assert _mcp_post(client, {"jsonrpc": "2.0", "id": 15, "method": "ping"}, headers=auth_headers).status_code == 404
    finally:
        app.config["MCP_ENABLED"] = True


def test_mcp_rbac_scope_and_supplier_masking(app, client, auth_headers):
    """Sales gets filtered tools, strict SELF scope, and masked supplier fields; warehouse/finance get role-matched access."""
    m = _seed_erp(client, auth_headers, suffix="RBAC")
    _, sales_h, sales_emp_id = _make_role_token(
        client, app, role_code="sales", username="mcp_sales", shop_id=m["shop"]["id"]
    )
    _, wh_h, _ = _make_role_token(client, app, role_code="warehouse", username="mcp_wh")
    _, fin_h, _ = _make_role_token(client, app, role_code="finance", username="mcp_fin")

    # Create an order belonging to a different sales rep (NOT mcp_sales)
    with app.app_context():
        other_emp = Employee(name="其他销售员", status=1)
        db.session.add(other_emp)
        db.session.commit()
        other_emp_id = other_emp.id

    other_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "employee_id": other_emp_id,
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]

    # Create an order belonging to sales + drop-ship it via admin
    sales_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "employee_id": sales_emp_id,
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    ship_ds = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": sales_order["id"],
            "warehouse_id": 0,
            "delivery_type": "DROP_SHIP",
            "supplier_id": m["sup"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-MCP-DS",
            "shipping_cost": "0.00",
        },
    )
    assert ship_ds.status_code == 201, ship_ds.get_json()

    # 1. Tool discovery filters by live RBAC permissions
    sales_tools = {
        t["name"]
        for t in _mcp_post(
            client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=sales_h
        ).get_json()["result"]["tools"]
    }
    assert "order_create" in sales_tools
    assert "fulfillment_create_sample_application" in sales_tools
    assert "finance_list_refunds" not in sales_tools
    assert "report_get_gift_summary" not in sales_tools
    assert "fulfillment_create_return_application" not in sales_tools

    # Direct invocation of unauthorized tool is blocked (isError=True)
    is_err, err_data = _rpc_tool_call(client, sales_h, "finance_list_refunds", {})
    assert is_err is True
    assert err_data["error"] == "PERMISSION_DENIED"

    is_err_fin, err_fin = _rpc_tool_call(
        client,
        fin_h,
        "order_create",
        {
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "200"}],
        },
    )
    assert is_err_fin is True
    assert err_fin["error"] == "PERMISSION_DENIED"

    # 2. Inventory batches & expiry alerts mask supplier source for sales, keep purchase_price
    is_err, batches_sales = _rpc_tool_call(
        client, sales_h, "inventory_list_batches", {"sku_id": m["sku"]["id"]}
    )
    assert is_err is False
    assert len(batches_sales["items"]) == 2
    for row in batches_sales["items"]:
        assert row["supplier_id"] is None
        assert row["inbound_no"] == ""
        assert Decimal(str(row["purchase_price"])) > 0

    # Sales cannot probe batches by supplier_id filter
    is_err, probe_err = _rpc_tool_call(
        client, sales_h, "inventory_list_batches", {"supplier_id": m["sup"]["id"]}
    )
    assert is_err is True
    assert probe_err["code"] == 40300

    # Expiry alerts also mask supplier for sales
    is_err, alerts_sales = _rpc_tool_call(
        client, sales_h, "inventory_get_expiry_alerts", {"warning_days": 60}
    )
    assert is_err is False
    assert len(alerts_sales["items"]) >= 1
    assert all(a["supplier_id"] is None for a in alerts_sales["items"])

    # Warehouse sees supplier_id
    is_err, batches_wh = _rpc_tool_call(
        client, wh_h, "inventory_list_batches", {"sku_id": m["sku"]["id"]}
    )
    assert is_err is False
    assert all(row["supplier_id"] == m["sup"]["id"] for row in batches_wh["items"])

    # 3. Data scope & drop-ship supplier masking on order detail
    is_err, other_res = _rpc_tool_call(
        client, sales_h, "order_get_detail", {"order_id": other_order["id"]}
    )
    assert is_err is True
    assert other_res["code"] == 40300

    is_err, own_res = _rpc_tool_call(
        client, sales_h, "order_get_detail", {"order_id": sales_order["id"]}
    )
    assert is_err is False
    assert own_res["deliveries"][0]["supplier_id"] is None
    assert own_res["deliveries"][0]["supplier_name"] == ""


def test_mcp_fefo_dry_run_and_controlled_write_safety(app, client, auth_headers):
    """FEFO dry-run is read-only; controlled writes enforce paid=False, auto_store=False, zero stock mutation."""
    m = _seed_erp(client, auth_headers, suffix="WRT")

    # Add an expired batch that FEFO must skip
    with app.app_context():
        exp_b = InventoryBatch(
            warehouse_id=m["wh"]["id"],
            sku_id=m["sku"]["id"],
            supplier_id=m["sup"]["id"],
            batch_no="MBAT-EXPIRED-WRT",
            purchase_price=Decimal("50.0000"),
            stock_qty=Decimal("10.0000"),
            available_qty=Decimal("10.0000"),
            locked_qty=Decimal("0.0000"),
            expire_date=date.today() - timedelta(days=2),
        )
        db.session.add(exp_b)
        db.session.commit()
        logs_before = db.session.query(InventoryLog).count()

    # 1. FEFO preview picks near_batch (5kg @ 100) then later_batch (2kg @ 120), skipping expired batch
    is_err, fefo = _rpc_tool_call(
        client,
        auth_headers,
        "inventory_preview_fefo_allocation",
        {"warehouse_id": m["wh"]["id"], "sku_id": m["sku"]["id"], "qty": "7"},
    )
    assert is_err is False
    assert fefo["dry_run"] is True
    assert fefo["sufficient"] is True
    assert Decimal(fefo["estimated_cost"]) == Decimal("740.00")
    assert [a["batch_no"] for a in fefo["allocations"]] == [
        m["near_batch"]["batch_no"],
        m["later_batch"]["batch_no"],
    ]
    assert "supplier_id" not in json.dumps(fefo)

    # Shortage case returns sufficient=False cleanly without error
    is_err, short = _rpc_tool_call(
        client,
        auth_headers,
        "inventory_preview_fefo_allocation",
        {"warehouse_id": m["wh"]["id"], "sku_id": m["sku"]["id"], "qty": "99"},
    )
    assert is_err is False
    assert short["sufficient"] is False
    assert Decimal(short["shortage_qty"]) == Decimal("84.0000")

    # 2. order_create forbids paid=True sneak-in and creates unpaid order with GIFT audit & zero stock change
    is_err, bad_ord = _rpc_tool_call(
        client,
        auth_headers,
        "order_create",
        {
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "200.00"}],
        },
    )
    assert is_err is True
    assert bad_ord["error"] == "VALIDATION_ERROR"

    is_err, created_ord = _rpc_tool_call(
        client,
        auth_headers,
        "order_create",
        {
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "idempotency_key": "mcp-ord-idem-1",
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "200.00"},
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "0.5",
                    "unit": "kg",
                    "line_type": "GIFT",
                    "line_reason": "MCP试单赠品",
                },
            ],
        },
    )
    assert is_err is False, created_ord
    assert int(created_ord["pay_status"]) == int(OrderPayStatus.UNPAID)
    assert Decimal(str(created_ord["pay_amount"])) == Decimal("400.00")

    with app.app_context():
        assert db.session.query(OrderPayment).filter_by(order_id=created_ord["id"]).count() == 0
        assert db.session.query(InventoryLog).count() == logs_before
        audit = (
            db.session.query(AuditLog)
            .filter_by(module="order", action="create", biz_id=str(created_ord["id"]))
            .first()
        )
        assert audit is not None and json.loads(audit.detail_json).get("free_line_items")

    # Ship order via regular ERP endpoint, then test MCP return application (auto_store forbidden -> APPLY only)
    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": created_ord["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-MCP-WRT",
            "shipping_cost": "0.00",
        },
    )
    assert ship_resp.status_code == 201, ship_resp.get_json()
    normal_oi_id = next(i["id"] for i in created_ord["items"] if i["line_type"] == "NORMAL")

    with app.app_context():
        logs_after_ship = db.session.query(InventoryLog).count()

    # Sneaking auto_store=True is rejected by schema (extra="forbid")
    is_err, bad_ret = _rpc_tool_call(
        client,
        auth_headers,
        "fulfillment_create_return_application",
        {
            "order_id": created_ord["id"],
            "warehouse_id": m["wh"]["id"],
            "auto_store": True,
            "items": [{"order_item_id": normal_oi_id, "return_qty": "1", "return_type": 1}],
        },
    )
    assert is_err is True
    assert bad_ret["error"] == "VALIDATION_ERROR"

    # Valid return application creates APPLY status without mutating stock
    is_err, ret_app = _rpc_tool_call(
        client,
        auth_headers,
        "fulfillment_create_return_application",
        {
            "order_id": created_ord["id"],
            "warehouse_id": m["wh"]["id"],
            "return_reason": "MCP提交退货申请",
            "items": [{"order_item_id": normal_oi_id, "return_qty": "1", "return_type": 1}],
        },
    )
    assert is_err is False, ret_app
    assert ret_app["status"] == "APPLY"

    # Valid sample application creates INIT status without mutating stock
    is_err, smp_app = _rpc_tool_call(
        client,
        auth_headers,
        "fulfillment_create_sample_application",
        {
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "0.1", "unit": "kg"}],
        },
    )
    assert is_err is False, smp_app
    assert smp_app["status"] == "INIT"

    with app.app_context():
        assert db.session.query(InventoryLog).count() == logs_after_ship


def test_mcp_stdio_transport_fail_closed_and_jsonrpc_framing(app, client, auth_headers, monkeypatch):
    """stdio refuses anonymous startup, authenticates via JWT or username, and keeps stdout clean JSON-RPC."""
    m = _seed_erp(client, auth_headers, suffix="STD")
    sales_token, _, _ = _make_role_token(
        client, app, role_code="sales", username="mcp_stdio_sales", shop_id=m["shop"]["id"]
    )

    # 1. Fail-closed when neither ERP_MCP_JWT nor ERP_MCP_USERNAME is set
    monkeypatch.delenv("ERP_MCP_JWT", raising=False)
    monkeypatch.delenv("ERP_MCP_USERNAME", raising=False)
    out = StringIO()
    err = StringIO()
    rc = serve_stdio(app, stdin=StringIO(""), stdout=out, stderr=err)
    assert rc == 2
    assert out.getvalue() == ""
    assert "auth failed" in err.getvalue()

    # 2. Authenticated via ERP_MCP_JWT: initialize + notification (silent) + whoami + masked batches
    monkeypatch.setenv("ERP_MCP_JWT", sales_token)
    requests_stream = StringIO(
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "erp://meta/whoami"}}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {"name": "inventory_list_batches", "arguments": {"sku_id": m["sku"]["id"]}},
                    }
                ),
            ]
        )
        + "\n"
    )
    out2 = StringIO()
    err2 = StringIO()
    rc2 = serve_stdio(app, stdin=requests_stream, stdout=out2, stderr=err2)
    assert rc2 == 0
    lines = [ln for ln in out2.getvalue().splitlines() if ln.strip()]
    # Exactly 3 JSON-RPC responses (notification produced zero stdout lines)
    assert len(lines) == 3
    r1, r2, r3 = (json.loads(ln) for ln in lines)
    assert r1["result"]["serverInfo"]["name"] == "xingchenbio-erp"
    whoami = json.loads(r2["result"]["contents"][0]["text"])
    assert whoami["username"] == "mcp_stdio_sales"
    assert whoami["can_view_supplier_source"] is False
    batches = json.loads(r3["result"]["content"][0]["text"])
    assert all(item["supplier_id"] is None for item in batches["items"])

    # 3. Authenticated via ERP_MCP_USERNAME (local trusted mode)
    monkeypatch.delenv("ERP_MCP_JWT", raising=False)
    monkeypatch.setenv("ERP_MCP_USERNAME", "mcp_stdio_sales")
    out3 = StringIO()
    err3 = StringIO()
    rc3 = serve_stdio(
        app,
        stdin=StringIO(json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}) + "\n"),
        stdout=out3,
        stderr=err3,
    )
    assert rc3 == 0
    assert json.loads(out3.getvalue().strip()) == {"jsonrpc": "2.0", "id": 9, "result": {}}
