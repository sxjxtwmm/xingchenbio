from __future__ import annotations

import ast
import base64
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests
from sqlalchemy import event, select

from app.core.constants import DataScope, LogisticsTransitState
from app.extensions import db
from app.integrations.logistics import (
    CARRIER_SPEC_MAP,
    LogisticsClient,
    LogisticsWebhookAuthError,
    compute_next_poll_at,
    extract_phone_tail,
    resolve_carrier_code,
)
from app.models.auth import AuditLog, Role, UserAccount, UserRole
from app.models.base import _now_naive
from app.models.fulfillment import DeliveryNote, LogisticsTrace
from app.models.org import Employee
from app.services.logistics_service import LogisticsService
from app.tasks.logistics_sync import sync_active_logistics_traces

def test_logistics_integration_module_has_zero_framework_imports():
    path = Path(__file__).resolve().parents[2] / "app/integrations/logistics.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])
    assert "flask" not in imported_roots
    assert "sqlalchemy" not in imported_roots


def test_resolve_carrier_code_and_phone_tail_and_backoff():
    assert resolve_carrier_code("顺丰速运") == ("SF", "顺丰速运", True)
    assert resolve_carrier_code("顺丰") == ("SF", "顺丰速运", True)
    assert resolve_carrier_code("sf") == ("SF", "顺丰速运", True)
    assert resolve_carrier_code("shunfeng") == ("SF", "顺丰速运", True)
    assert resolve_carrier_code("京东快递") == ("JD", "京东快递", False)
    assert resolve_carrier_code("京东") == ("JD", "京东快递", False)
    assert resolve_carrier_code("德邦快递") == ("DEPPON", "德邦快递", False)
    assert resolve_carrier_code("德邦") == ("DEPPON", "德邦快递", False)
    assert resolve_carrier_code("安能物流") == ("ANE", "安能物流", False)
    assert resolve_carrier_code("安能") == ("ANE", "安能物流", False)
    assert resolve_carrier_code("中通速运") == ("ZTO_EXPRESS", "中通速运", False)
    assert resolve_carrier_code("中通") == ("ZTO_EXPRESS", "中通速运", False)
    assert resolve_carrier_code("中通快运") == ("ZTO_FREIGHT", "中通快运", False)
    assert resolve_carrier_code("ytO") == ("YTO", "ytO", False)
    assert resolve_carrier_code("") == ("OTHER", "", False)
    assert CARRIER_SPEC_MAP["顺丰速运"].kuaidi100_code == "shunfeng"
    assert CARRIER_SPEC_MAP["顺丰速运"].kuaidiniao_code == "SF"

    assert extract_phone_tail("138-0013-8000") == "8000"
    assert extract_phone_tail("+86 139 0000 2222") == "2222"
    assert extract_phone_tail("1234") == "1234"
    assert extract_phone_tail("123") == ""
    assert extract_phone_tail(None) == ""
    assert extract_phone_tail("") == ""

    now = datetime(2026, 12, 31, 10, 0, 0)
    assert compute_next_poll_at(now, LogisticsTransitState.SIGNED.value, 0) is None
    assert compute_next_poll_at(now, LogisticsTransitState.RETURNED.value, 3) is None
    assert (
        compute_next_poll_at(now, LogisticsTransitState.OUT_FOR_DELIVERY.value, 0)
        == now + timedelta(minutes=30)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.IN_TRANSIT.value, 0)
        == now + timedelta(minutes=120)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.PENDING_PICKUP.value, 0)
        == now + timedelta(minutes=120)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.EXCEPTION.value, 0)
        == now + timedelta(minutes=120)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.UNKNOWN.value, 0)
        == now + timedelta(minutes=60)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.IN_TRANSIT.value, 1)
        == now + timedelta(minutes=120)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.IN_TRANSIT.value, 2)
        == now + timedelta(minutes=240)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.IN_TRANSIT.value, 4)
        == now + timedelta(minutes=960)
    )
    assert (
        compute_next_poll_at(now, LogisticsTransitState.IN_TRANSIT.value, 9)
        == now + timedelta(minutes=960)
    )


def test_unconfigured_real_providers_return_explicit_error_without_fake_data():
    with patch("app.integrations.logistics.requests.post") as mock_post:
        kd100 = LogisticsClient(provider="kuaidi100", app_key="", customer_code="")
        res1 = kd100.query_trace(carrier_code="顺丰速运", tracking_no="SF123456")
        assert res1.ok is False
        assert "未配置快递100凭证" in res1.error
        assert res1.traces == ()
        assert res1.transit_state == LogisticsTransitState.UNKNOWN.value

        kdn = LogisticsClient(provider="kuaidiniao", app_key="", customer_code="")
        res2 = kdn.query_trace(carrier_code="京东快递", tracking_no="JD123456")
        assert res2.ok is False
        assert "未配置快递鸟凭证" in res2.error
        assert res2.traces == ()
        assert res2.transit_state == LogisticsTransitState.UNKNOWN.value

        mock_post.assert_not_called()


def test_kuaidi100_signing_query_parsing_and_webhook_verification():
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "status": "200",
        "message": "ok",
        "state": "5",
        "com": "shunfeng",
        "nu": "SF100889900",
        "data": [
            {
                "ftime": "2026-12-31 09:30:00",
                "context": "【上海市】派件员正在派送",
                "areaName": "上海市",
                "status": "派件",
            },
            {
                "ftime": "2026-12-30 18:10:00",
                "context": "【西安市】顺丰速运已揽收",
                "areaName": "西安市",
                "status": "揽收",
            },
        ],
    }

    client = LogisticsClient(
        provider="kuaidi100",
        app_key="secret_key_100",
        customer_code="CUST_100",
        timeout=2.5,
    )
    with patch("app.integrations.logistics.requests.post", return_value=fake_resp) as mock_post:
        result = client.query_trace(
            carrier_code="顺丰速运",
            tracking_no="SF100889900",
            phone_tail="13800008899",
        )

    assert mock_post.call_count == 1
    posted = mock_post.call_args.kwargs["data"]
    assert posted["customer"] == "CUST_100"
    param_obj = json.loads(posted["param"])
    assert param_obj == {
        "com": "shunfeng",
        "num": "SF100889900",
        "phone": "8899",
        "resultv2": "4",
    }
    expected_sign = hashlib.md5(
        f"{posted['param']}secret_key_100CUST_100".encode()
    ).hexdigest().upper()
    assert posted["sign"] == expected_sign

    assert result.ok is True
    assert result.carrier_code == "SF"
    assert result.transit_state == LogisticsTransitState.OUT_FOR_DELIVERY.value
    assert result.is_terminal is False
    assert len(result.traces) == 2
    assert result.latest_context == "【上海市】派件员正在派送"
    assert result.latest_node_time == datetime(2026, 12, 31, 9, 30, 0)

    salt = "kd100-webhook-salt"
    param_str = json.dumps(
        {
            "status": "shutdown",
            "lastResult": {
                "com": "shunfeng",
                "nu": "SF100889900",
                "state": "3",
                "status": "200",
                "data": [
                    {
                        "ftime": "2026-12-31 11:20:00",
                        "context": "【上海市】已签收，签收人：前台",
                        "areaName": "上海市",
                        "status": "签收",
                    }
                ],
            },
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )
    good_sign = hashlib.md5(f"{param_str}{salt}".encode()).hexdigest().upper()
    parsed = client.verify_and_parse_webhook({"param": param_str, "sign": good_sign}, secret=salt)
    assert parsed.ok is True
    assert parsed.carrier_code == "SF"
    assert parsed.transit_state == LogisticsTransitState.SIGNED.value
    assert parsed.is_terminal is True
    assert parsed.signed_at == datetime(2026, 12, 31, 11, 20, 0)

    with pytest.raises(LogisticsWebhookAuthError):
        client.verify_and_parse_webhook({"param": param_str, "sign": "BADSIGN"}, secret=salt)

    with pytest.raises(LogisticsWebhookAuthError):
        client.verify_and_parse_webhook({"param": param_str, "sign": good_sign}, secret="")


def test_kuaidiniao_datasign_query_and_newest_first_sorting():
    fake_resp = MagicMock()
    fake_resp.raise_for_status.return_value = None
    fake_resp.json.return_value = {
        "Success": True,
        "ShipperCode": "SF",
        "LogisticCode": "SF77889900",
        "State": "2",
        "Traces": [
            {"AcceptTime": "2026-12-30 10:00:00", "AcceptStation": "【西安市】已揽件"},
            {"AcceptTime": "2026-12-31 08:15:00", "AcceptStation": "【上海市】到达分拨中心"},
        ],
    }

    client = LogisticsClient(
        provider="kuaidiniao",
        app_key="kdn_app_key",
        customer_code="E_BIZ_99",
    )
    with patch("app.integrations.logistics.requests.post", return_value=fake_resp) as mock_post:
        result = client.query_trace(
            carrier_code="顺丰速运",
            tracking_no="SF77889900",
            phone_tail="13911112222",
        )

    posted = mock_post.call_args.kwargs["data"]
    assert posted["EBusinessID"] == "E_BIZ_99"
    assert posted["RequestType"] == "1002"
    assert posted["DataType"] == "2"
    req_obj = json.loads(posted["RequestData"])
    assert req_obj == {
        "ShipperCode": "SF",
        "LogisticCode": "SF77889900",
        "CustomerName": "2222",
    }
    expected_md5 = hashlib.md5(f"{posted['RequestData']}kdn_app_key".encode()).hexdigest()
    expected_sign = base64.b64encode(expected_md5.encode("utf-8")).decode("ascii")
    assert posted["DataSign"] == expected_sign

    assert result.ok is True
    assert result.transit_state == LogisticsTransitState.IN_TRANSIT.value
    assert result.traces[0].context == "【上海市】到达分拨中心"
    assert result.traces[1].context == "【西安市】已揽件"
    assert result.latest_node_time == datetime(2026, 12, 31, 8, 15, 0)


def _seed_env(client, headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=headers,
        json={
            "entity_name": "路由测试主体有限公司",
            "taxpayer_type": "GENERAL",
            "tax_no": "91610100MARTE001",
            "legal_person": "张总",
            "contact_person": "李财务",
            "contact_phone": "13800001111",
        },
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": "路由测试店", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": "RTEWH", "warehouse_name": "路由测试仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": "SUP-RTE-01", "supplier_name": "高度机密代发原料厂"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={
            "customer_name": "路由测试客户",
            "customer_type": 1,
            "license_name": "路由测试客户有限公司",
            "credit_code": "91610100MACUST99",
            "contact_person": "周采购",
            "phone": "13912345678",
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": "白藜芦醇提取物", "cas_no": "501-36-0"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "RTE-RES-01",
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
            "batch_no": "B-RTE-01",
            "qty": "100.0000",
            "purchase_price": "100.0000",
            "expire_date": "2028-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()
    return {"shop": shop, "wh": wh, "sup": sup, "cust": cust, "sku": sku}


def _create_order(
    client,
    headers,
    env,
    *,
    qty: str = "2.0000",
    employee_id: int | None = None,
    remark: str = "",
):
    payload = {
        "shop_id": env["shop"]["id"],
        "customer_id": env["cust"]["id"],
        "consignee": "周收货",
        "consignee_phone": "139-1234-5678",
        "paid": True,
        "remark": remark,
        "items": [
            {
                "sku_id": env["sku"]["id"],
                "quantity": qty,
                "unit": "kg",
                "unit_price": "220.0000",
            }
        ],
    }
    if employee_id is not None:
        payload["employee_id"] = employee_id
    resp = client.post("/api/v1/orders", headers=headers, json=payload)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _create_user_with_role(client, app, *, username: str, role_code: str, data_scope: str):
    with app.app_context():
        emp = Employee(name=f"测试-{username}", status=1)
        db.session.add(emp)
        db.session.flush()
        role = db.session.query(Role).filter(Role.role_code == role_code).one()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=data_scope,
            status=1,
            token_version=1,
        )
        user.set_password("Password123!")
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        emp_id = emp.id
        db.session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Password123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return emp_id, {"Authorization": f"Bearer {token}"}


def test_tracking_upload_after_ship_audit_and_batched_enrichment(client, auth_headers, app):
    app.config["LOGISTICS_PROVIDER"] = "mock"
    env = _seed_env(client, auth_headers)
    order1 = _create_order(client, auth_headers, env, qty="2.0000", remark="order-1")
    order2 = _create_order(client, auth_headers, env, qty="2.0000", remark="order-2")

    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order1["id"],
            "warehouse_id": env["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "",
            "shipping_cost": "15.00",
            "items": [{"order_item_id": order1["items"][0]["id"], "quantity": "2.0000"}],
        },
    )
    assert ship_resp.status_code == 201, ship_resp.get_json()
    dn1 = ship_resp.get_json()["data"]

    empty_trace = client.get(
        f"/api/v1/fulfillment/logistics/deliveries/{dn1['id']}/trace",
        headers=auth_headers,
    )
    assert empty_trace.status_code == 200
    assert empty_trace.get_json()["data"]["has_tracking"] is False

    patch_resp = client.patch(
        f"/api/v1/fulfillment/deliveries/{dn1['id']}/tracking",
        headers=auth_headers,
        json={
            "logistics_company": "顺丰速运",
            "tracking_no": "SF202612310001",
        },
    )
    assert patch_resp.status_code == 200, patch_resp.get_json()
    patched_dn = patch_resp.get_json()["data"]
    assert patched_dn["tracking_no"] == "SF202612310001"
    assert patched_dn["transit_state"] == "IN_TRANSIT"
    assert "张江集散中心" in patched_dn["latest_route_context"]
    assert patched_dn["latest_route_time"] is not None
    assert patched_dn["is_terminal"] is False
    assert patched_dn["needs_sign_confirm"] is False

    with app.app_context():
        audit = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "fulfillment",
                AuditLog.action == "update_delivery_tracking",
                AuditLog.biz_id == dn1["id"],
            )
        ).first()
        assert audit is not None
        detail = json.loads(audit.detail_json or "{}")
        assert detail["old_tracking_no"] == ""
        assert detail["new_tracking_no"] == "SF202612310001"
        assert detail["new_logistics_company"] == "顺丰速运"

    batch_resp = client.post(
        "/api/v1/fulfillment/deliveries/batch",
        headers=auth_headers,
        json={
            "order_id": order2["id"],
            "packages": [
                {
                    "warehouse_id": env["wh"]["id"],
                    "delivery_type": "SELF",
                    "logistics_company": "京东快递",
                    "tracking_no": "JD20261231P",
                    "shipping_cost": "10.00",
                    "items": [{"order_item_id": order2["items"][0]["id"], "quantity": "2.0000"}],
                }
            ],
        },
    )
    assert batch_resp.status_code == 201, batch_resp.get_json()
    dn2 = batch_resp.get_json()["data"]["deliveries"][0]
    assert dn2["transit_state"] == "OUT_FOR_DELIVERY"

    trace_queries: list[str] = []

    def _on_sql(_conn, _cursor, statement, _parameters, _context, _executemany):
        if "logistics_trace" in statement.lower():
            trace_queries.append(statement)

    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", _on_sql)
        try:
            orders_resp = client.get("/api/v1/orders?page_size=20", headers=auth_headers)
        finally:
            event.remove(db.engine, "before_cursor_execute", _on_sql)

    assert orders_resp.status_code == 200
    assert len(trace_queries) == 1
    by_order = {row["id"]: row for row in orders_resp.get_json()["data"]["items"]}
    ti1 = by_order[order1["id"]]["tracking_items"][0]
    assert ti1["delivery_id"] == dn1["id"]
    assert ti1["transit_state"] == "IN_TRANSIT"
    assert "张江集散中心" in ti1["latest_route_context"]
    assert ti1["latest_route_time"] is not None
    assert ti1["is_terminal"] is False
    assert ti1["needs_sign_confirm"] is False

    ti2 = by_order[order2["id"]]["tracking_items"][0]
    assert ti2["delivery_id"] == dn2["id"]
    assert ti2["transit_state"] == "OUT_FOR_DELIVERY"

    order_detail = client.get(
        f"/api/v1/orders/{order1['id']}", headers=auth_headers
    ).get_json()["data"]
    assert order_detail["deliveries"][0]["transit_state"] == "IN_TRANSIT"
    assert "张江集散中心" in order_detail["deliveries"][0]["latest_route_context"]

    dn_list = client.get(
        "/api/v1/fulfillment/deliveries", headers=auth_headers
    ).get_json()["data"]["items"]
    dn_by_id = {d["id"]: d for d in dn_list}
    assert dn_by_id[dn1["id"]]["transit_state"] == "IN_TRANSIT"
    assert dn_by_id[dn2["id"]]["transit_state"] == "OUT_FOR_DELIVERY"

    dn_detail = client.get(
        f"/api/v1/fulfillment/deliveries/{dn1['id']}", headers=auth_headers
    ).get_json()["data"]
    assert dn_detail["transit_state"] == "IN_TRANSIT"
    assert dn_detail["latest_route_time"] is not None


def test_safe_prompt_mode_never_auto_mutates_delivery_status(client, auth_headers, app):
    app.config["LOGISTICS_PROVIDER"] = "mock"
    env = _seed_env(client, auth_headers)
    order = _create_order(client, auth_headers, env, qty="2.0000")

    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": env["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF20261231SIGN",
            "shipping_cost": "12.00",
            "items": [{"order_item_id": order["items"][0]["id"], "quantity": "2.0000"}],
        },
    )
    assert ship_resp.status_code == 201, ship_resp.get_json()
    dn = ship_resp.get_json()["data"]

    assert dn["status"] == "SHIPPED"
    assert dn["transit_state"] == "SIGNED"
    assert dn["is_terminal"] is True
    assert dn["needs_sign_confirm"] is True

    trace_data = client.get(
        f"/api/v1/fulfillment/logistics/deliveries/{dn['id']}/trace",
        headers=auth_headers,
    ).get_json()["data"]
    assert trace_data["delivery_status"] == "SHIPPED"
    assert trace_data["transit_state"] == "SIGNED"
    assert trace_data["needs_sign_confirm"] is True
    assert len(trace_data["traces"]) == 4

    order_row = client.get("/api/v1/orders", headers=auth_headers).get_json()["data"]["items"][0]
    assert order_row["tracking_items"][0]["needs_sign_confirm"] is True
    assert order_row["tracking_items"][0]["status"] == "SHIPPED"

    sign_resp = client.patch(
        f"/api/v1/fulfillment/deliveries/{dn['id']}/sign",
        headers=auth_headers,
    )
    assert sign_resp.status_code == 200
    after_trace = client.get(
        f"/api/v1/fulfillment/logistics/deliveries/{dn['id']}/trace",
        headers=auth_headers,
    ).get_json()["data"]
    assert after_trace["delivery_status"] == "SIGNED"
    assert after_trace["needs_sign_confirm"] is False


def test_manual_refresh_cooldown_prevents_double_upstream_hit(client, auth_headers, app):
    app.config["LOGISTICS_PROVIDER"] = "mock"
    app.config["LOGISTICS_SYNC_ON_WRITE"] = False
    app.config["LOGISTICS_REFRESH_COOLDOWN_SECONDS"] = 600
    env = _seed_env(client, auth_headers)
    order = _create_order(client, auth_headers, env, qty="2.0000")

    dn = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": env["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-COOLDOWN-001",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": order["items"][0]["id"], "quantity": "2.0000"}],
        },
    ).get_json()["data"]

    with patch.object(
        LogisticsClient, "query_trace", wraps=LogisticsClient(provider="mock").query_trace
    ) as spy_query:
        r1 = client.post(
            f"/api/v1/fulfillment/logistics/deliveries/{dn['id']}/refresh",
            headers=auth_headers,
        )
        assert r1.status_code == 200, r1.get_json()
        d1 = r1.get_json()["data"]
        assert d1["cooldown_active"] is False
        assert d1["transit_state"] == "IN_TRANSIT"
        assert spy_query.call_count == 1

        r2 = client.post(
            f"/api/v1/fulfillment/logistics/deliveries/{dn['id']}/refresh",
            headers=auth_headers,
        )
        assert r2.status_code == 200, r2.get_json()
        d2 = r2.get_json()["data"]
        assert d2["cooldown_active"] is True
        assert d2["cooldown_remaining_seconds"] > 0
        assert d2["transit_state"] == "IN_TRANSIT"
        assert spy_query.call_count == 1


def test_kuaidi100_webhook_auth_terminal_update_and_monotonic_guard(client, auth_headers, app):
    app.config["LOGISTICS_PROVIDER"] = "kuaidi100"
    app.config["LOGISTICS_SYNC_ON_WRITE"] = False
    env = _seed_env(client, auth_headers)
    order = _create_order(client, auth_headers, env, qty="2.0000")

    dn = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": env["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-HOOK-001",
            "shipping_cost": "12.00",
            "items": [{"order_item_id": order["items"][0]["id"], "quantity": "2.0000"}],
        },
    ).get_json()["data"]

    signed_param = json.dumps(
        {
            "status": "shutdown",
            "lastResult": {
                "com": "shunfeng",
                "nu": "SF-HOOK-001",
                "state": "3",
                "status": "200",
                "data": [
                    {
                        "ftime": "2026-12-31 15:00:00",
                        "context": "【上海市】快件已签收，签收人：王工",
                        "areaName": "上海市",
                        "status": "签收",
                    }
                ],
            },
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )

    app.config["LOGISTICS_WEBHOOK_SECRET"] = ""
    r_no_secret = client.post(
        "/api/v1/fulfillment/logistics/webhook/kuaidi100",
        data={"param": signed_param, "sign": "ANY"},
    )
    assert r_no_secret.status_code == 403

    secret = "super-secret-salt-2026"
    app.config["LOGISTICS_WEBHOOK_SECRET"] = secret
    r_bad = client.post(
        "/api/v1/fulfillment/logistics/webhook/kuaidi100",
        data={"param": signed_param, "sign": "INVALID_SIGN"},
    )
    assert r_bad.status_code == 403

    good_sign = hashlib.md5(f"{signed_param}{secret}".encode()).hexdigest().upper()
    r_ok = client.post(
        "/api/v1/fulfillment/logistics/webhook/kuaidi100",
        data={"param": signed_param, "sign": good_sign},
    )
    assert r_ok.status_code == 200, r_ok.get_json()
    ack = r_ok.get_json()
    assert ack["result"] is True
    assert ack["returnCode"] == "200"

    with app.app_context():
        trace = db.session.scalars(
            select(LogisticsTrace).where(LogisticsTrace.tracking_no == "SF-HOOK-001")
        ).one()
        assert trace.transit_state == "SIGNED"
        assert trace.is_terminal == 1
        assert trace.next_poll_at is None
        assert trace.signed_at == datetime(2026, 12, 31, 15, 0, 0)
        dn_row = db.session.get(DeliveryNote, dn["id"])
        assert dn_row.status == "SHIPPED"

    stale_param = json.dumps(
        {
            "status": "polling",
            "lastResult": {
                "com": "shunfeng",
                "nu": "SF-HOOK-001",
                "state": "0",
                "status": "200",
                "data": [
                    {
                        "ftime": "2026-12-30 22:00:00",
                        "context": "【郑州市】中转发出",
                        "areaName": "郑州市",
                        "status": "在途",
                    }
                ],
            },
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )
    stale_sign = hashlib.md5(f"{stale_param}{secret}".encode()).hexdigest().upper()
    r_stale = client.post(
        "/api/v1/fulfillment/logistics/webhook/kuaidi100",
        data={"param": stale_param, "sign": stale_sign},
    )
    assert r_stale.status_code == 200
    with app.app_context():
        trace = db.session.scalars(
            select(LogisticsTrace).where(LogisticsTrace.tracking_no == "SF-HOOK-001")
        ).one()
        assert trace.transit_state == "SIGNED"
        assert trace.is_terminal == 1
        assert "王工" in (trace.latest_context or "")


def test_rbac_and_supplier_isolation_on_tracking_and_trace_endpoints(client, auth_headers, app):
    app.config["LOGISTICS_PROVIDER"] = "mock"
    env = _seed_env(client, auth_headers)

    sales_a_id, sales_a_headers = _create_user_with_role(
        client, app, username="sales_a_logi", role_code="sales", data_scope=DataScope.SELF.value
    )
    sales_b_id, sales_b_headers = _create_user_with_role(
        client, app, username="sales_b_logi", role_code="sales", data_scope=DataScope.SELF.value
    )
    _wh_id, wh_headers = _create_user_with_role(
        client, app, username="wh_logi", role_code="warehouse", data_scope=DataScope.COMPANY.value
    )

    order_a = _create_order(client, auth_headers, env, qty="2.0000", employee_id=sales_a_id)
    order_b = _create_order(client, auth_headers, env, qty="2.0000", employee_id=sales_b_id)

    dn_a = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=wh_headers,
        json={
            "order_id": order_a["id"],
            "warehouse_id": 0,
            "delivery_type": "DROP_SHIP",
            "supplier_id": env["sup"]["id"],
            "logistics_company": "德邦快递",
            "tracking_no": "DB-ISO-001",
            "shipping_cost": "20.00",
            "items": [
                {
                    "order_item_id": order_a["items"][0]["id"],
                    "quantity": "2.0000",
                    "drop_ship_cost_price": "95.0000",
                }
            ],
        },
    ).get_json()["data"]

    dn_b = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=wh_headers,
        json={
            "order_id": order_b["id"],
            "warehouse_id": env["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-OTHER-002",
            "shipping_cost": "12.00",
            "items": [{"order_item_id": order_b["items"][0]["id"], "quantity": "2.0000"}],
        },
    ).get_json()["data"]

    r_sales_patch = client.patch(
        f"/api/v1/fulfillment/deliveries/{dn_a['id']}/tracking",
        headers=sales_a_headers,
        json={"logistics_company": "顺丰速运", "tracking_no": "SF-HACK-01"},
    )
    assert r_sales_patch.status_code == 403

    r_wh_patch = client.patch(
        f"/api/v1/fulfillment/deliveries/{dn_a['id']}/tracking",
        headers=wh_headers,
        json={"logistics_company": "德邦快递", "tracking_no": "DB-ISO-002"},
    )
    assert r_wh_patch.status_code == 200

    r_own_trace = client.get(
        f"/api/v1/fulfillment/logistics/deliveries/{dn_a['id']}/trace",
        headers=sales_a_headers,
    )
    assert r_own_trace.status_code == 200
    trace_body = r_own_trace.get_json()["data"]
    for forbidden in ("supplier_id", "supplier_name", "delivery_type"):
        assert forbidden not in trace_body
    assert "高度机密代发原料厂" not in json.dumps(trace_body, ensure_ascii=False)

    r_own_refresh = client.post(
        f"/api/v1/fulfillment/logistics/deliveries/{dn_a['id']}/refresh",
        headers=sales_a_headers,
    )
    assert r_own_refresh.status_code == 200
    refresh_body = r_own_refresh.get_json()["data"]
    for forbidden in ("supplier_id", "supplier_name", "delivery_type"):
        assert forbidden not in refresh_body
    assert "高度机密代发原料厂" not in json.dumps(refresh_body, ensure_ascii=False)

    r_orders = client.get("/api/v1/orders", headers=sales_a_headers)
    assert r_orders.status_code == 200
    assert "高度机密代发原料厂" not in json.dumps(r_orders.get_json(), ensure_ascii=False)

    assert (
        client.get(
            f"/api/v1/fulfillment/logistics/deliveries/{dn_b['id']}/trace",
            headers=sales_a_headers,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/fulfillment/logistics/deliveries/{dn_b['id']}/refresh",
            headers=sales_a_headers,
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/fulfillment/logistics/deliveries/{dn_a['id']}/trace",
            headers=sales_b_headers,
        ).status_code
        == 403
    )


def test_upstream_timeout_never_fails_shipment_or_tracking_upload(client, auth_headers, app):
    app.config["LOGISTICS_PROVIDER"] = "kuaidi100"
    app.config["LOGISTICS_APP_KEY"] = "test-key"
    app.config["LOGISTICS_CUSTOMER_CODE"] = "test-customer"
    app.config["LOGISTICS_SYNC_ON_WRITE"] = True

    env = _seed_env(client, auth_headers)
    order = _create_order(client, auth_headers, env, qty="2.0000")

    with patch(
        "app.integrations.logistics.requests.post",
        side_effect=requests.Timeout("upstream timeout"),
    ):
        ship_resp = client.post(
            "/api/v1/fulfillment/deliveries",
            headers=auth_headers,
            json={
                "order_id": order["id"],
                "warehouse_id": env["wh"]["id"],
                "delivery_type": "SELF",
                "logistics_company": "顺丰速运",
                "tracking_no": "SF-TIMEOUT-01",
                "shipping_cost": "12.00",
                "items": [{"order_item_id": order["items"][0]["id"], "quantity": "2.0000"}],
            },
        )
        assert ship_resp.status_code == 201, ship_resp.get_json()
        dn = ship_resp.get_json()["data"]
        assert dn["tracking_no"] == "SF-TIMEOUT-01"
        assert "upstream timeout" in dn["trace_error"]

        patch_resp = client.patch(
            f"/api/v1/fulfillment/deliveries/{dn['id']}/tracking",
            headers=auth_headers,
            json={
                "logistics_company": "京东快递",
                "tracking_no": "JD-TIMEOUT-02",
            },
        )
        assert patch_resp.status_code == 200, patch_resp.get_json()
        updated = patch_resp.get_json()["data"]
        assert updated["tracking_no"] == "JD-TIMEOUT-02"
        assert "upstream timeout" in updated["trace_error"]

    with app.app_context():
        trace = db.session.scalars(
            select(LogisticsTrace).where(LogisticsTrace.tracking_no == "JD-TIMEOUT-02")
        ).one()
        assert trace.poll_fail_count == 1
        assert "upstream timeout" in (trace.last_error or "")


def test_poll_due_traces_skips_terminal_and_future_records(app):
    app.config["LOGISTICS_PROVIDER"] = "mock"
    now = _now_naive()

    with app.app_context():
        due_in_transit = LogisticsTrace(
            carrier_code="SF",
            carrier_name="顺丰速运",
            tracking_no="SF-POLL-SIGN",
            provider="mock",
            transit_state=LogisticsTransitState.IN_TRANSIT.value,
            is_terminal=0,
            next_poll_at=now - timedelta(minutes=5),
        )
        already_terminal = LogisticsTrace(
            carrier_code="JD",
            carrier_name="京东快递",
            tracking_no="JD-POLL-DONE",
            provider="mock",
            transit_state=LogisticsTransitState.SIGNED.value,
            latest_context="历史签收快照",
            is_terminal=1,
            next_poll_at=now - timedelta(hours=1),
        )
        future_due = LogisticsTrace(
            carrier_code="DEPPON",
            carrier_name="德邦快递",
            tracking_no="DB-POLL-FUTURE",
            provider="mock",
            transit_state=LogisticsTransitState.IN_TRANSIT.value,
            is_terminal=0,
            next_poll_at=now + timedelta(hours=2),
        )
        db.session.add_all([due_in_transit, already_terminal, future_due])
        db.session.commit()

        summary = LogisticsService().poll_due_traces(limit=100)
        assert summary == {"polled": 1, "updated": 1, "signed": 1, "failed": 0}

        refreshed_due = db.session.scalars(
            select(LogisticsTrace).where(LogisticsTrace.tracking_no == "SF-POLL-SIGN")
        ).one()
        assert refreshed_due.transit_state == "SIGNED"
        assert refreshed_due.is_terminal == 1
        assert refreshed_due.next_poll_at is None

        untouched_terminal = db.session.scalars(
            select(LogisticsTrace).where(LogisticsTrace.tracking_no == "JD-POLL-DONE")
        ).one()
        assert untouched_terminal.latest_context == "历史签收快照"
        assert untouched_terminal.last_queried_at is None

        untouched_future = db.session.scalars(
            select(LogisticsTrace).where(LogisticsTrace.tracking_no == "DB-POLL-FUTURE")
        ).one()
        assert untouched_future.last_queried_at is None

        task_res = sync_active_logistics_traces.run(limit=50)
        assert task_res == {"polled": 0, "updated": 0, "signed": 0, "failed": 0}
