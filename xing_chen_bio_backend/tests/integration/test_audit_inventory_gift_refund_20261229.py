from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import io
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.config import _resolve_refund_approval_threshold
from app.core.constants import (
    DELETED_AT_ZERO,
    DataScope,
    InboundType,
    InventoryRefType,
    RefundKind,
)
from app.core.context import RequestContext
from app.core.exceptions import ConflictError
from app.extensions import db
from app.mcp.stdio import serve_stdio
from app.models.auth import AuditLog, IdempotencyRecord, Permission, Role, RolePermission, UserAccount, UserRole
from app.models.finance import MonthlyStatement, Refund
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.order import OrderInfo
from app.models.org import Employee, EmployeeShopCharge
from app.schemas.order import OrderCreateSchema, OrderItemInput, RefundCreateSchema
from app.services.auth_service import AuthService
from app.services.finance_service import FinanceService
from app.services.inventory_service import InventoryService
from app.services.order_service import OrderService


def _create_role_user_headers(
    client,
    app,
    *,
    username: str,
    role_codes: list[str] | None = None,
    perm_codes: list[str] | None = None,
    data_scope: str = DataScope.COMPANY.value,
    is_super_admin: int = 0,
    with_employee: bool = True,
    shop_ids: list[int] | None = None,
) -> tuple[dict[str, str], int, int | None]:
    with app.app_context():
        emp_id: int | None = None
        if with_employee:
            emp = Employee(name=f"员工-{username}", status=1)
            db.session.add(emp)
            db.session.flush()
            emp_id = int(emp.id)

        user = UserAccount(
            username=username,
            employee_id=emp_id,
            is_super_admin=is_super_admin,
            data_scope=data_scope,
            status=1,
            token_version=1,
        )
        user.set_password("AuditPass123!")
        db.session.add(user)
        db.session.flush()

        for rcode in role_codes or []:
            role = db.session.scalars(
                select(Role).where(Role.role_code == rcode, Role.deleted_at == DELETED_AT_ZERO)
            ).one()
            db.session.add(UserRole(user_id=user.id, role_id=role.id))

        if perm_codes:
            custom_role = Role(
                role_code=f"custom_{username}",
                role_name=f"自定义-{username}",
                data_scope=data_scope,
            )
            db.session.add(custom_role)
            db.session.flush()
            for pcode in perm_codes:
                perm = db.session.scalars(
                    select(Permission).where(Permission.perm_code == pcode)
                ).one()
                db.session.add(RolePermission(role_id=custom_role.id, permission_id=perm.id))
            db.session.add(UserRole(user_id=user.id, role_id=custom_role.id))

        if emp_id is not None and shop_ids:
            for sid in shop_ids:
                db.session.add(
                    EmployeeShopCharge(
                        employee_id=emp_id,
                        shop_id=sid,
                        start_date=date(2025, 1, 1),
                        is_valid=1,
                    )
                )

        db.session.commit()
        uid = int(user.id)

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "AuditPass123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}, uid, emp_id


def _post_ok(client, url: str, headers: dict[str, str], payload: dict) -> dict:
    resp = client.post(url, headers=headers, json=payload)
    assert resp.status_code in (200, 201), f"POST {url} failed ({resp.status_code}): {resp.get_json()}"
    return resp.get_json()["data"]


def _create_customer_for(client, headers: dict[str, str], *, suffix: str) -> dict:
    return _post_ok(
        client,
        "/api/v1/partners/customers",
        headers,
        {
            "customer_name": f"华东制药-{suffix}",
            "customer_type": 1,
            "license_name": f"华东生物制药股份-{suffix}",
            "credit_code": f"91320000XY{suffix[:8].upper():<8}".replace(" ", "9"),
            "contact_person": "李经理",
            "phone": "13900139001",
            "settlement_type": "PREPAID",
            "credit_limit": "0.00",
        },
    )


def _bootstrap_master_data(client, auth_headers, *, suffix: str, stock_qty: str = "100.0000") -> dict:
    entity = _post_ok(
        client,
        "/api/v1/org/entities",
        auth_headers,
        {"entity_name": f"星尘主体-{suffix}", "taxpayer_type": "GENERAL"},
    )
    shop = _post_ok(
        client,
        "/api/v1/org/shops",
        auth_headers,
        {"entity_id": entity["id"], "shop_name": f"店铺-{suffix}", "platform": "OFFLINE"},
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
        {"supplier_code": f"SUP-{suffix}", "supplier_name": f"机密原厂-{suffix}"},
    )
    cust = _post_ok(
        client,
        "/api/v1/partners/customers",
        auth_headers,
        {
            "customer_name": f"客户-{suffix}",
            "customer_type": 1,
            "license_name": f"星尘客户有限公司-{suffix}",
            "credit_code": f"91310000MA{suffix[:8].upper():<8}".replace(" ", "0"),
            "contact_person": "张总",
            "phone": "13800138999",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "50000.00",
        },
    )
    spu = _post_ok(
        client,
        "/api/v1/products/spus",
        auth_headers,
        {"product_name": f"提取物-{suffix}", "cas_no": f"1000-{suffix}"},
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
    batch = _post_ok(
        client,
        "/api/v1/inventory/inbound",
        auth_headers,
        {
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": f"LOT-{suffix}",
            "qty": stock_qty,
            "purchase_price": "100.0000",
            "expire_date": (date.today() + timedelta(days=180)).isoformat(),
        },
    )
    return {
        "entity": entity,
        "shop": shop,
        "warehouse": wh,
        "supplier": sup,
        "customer": cust,
        "spu": spu,
        "sku": sku,
        "batch": batch,
    }


def _mcp_http_call(client, headers: dict[str, str], tool_name: str, arguments: dict) -> dict:
    resp = client.post(
        "/api/v1/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
    )
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["result"]


def test_a01_mcp_sample_application_must_not_deduct_stock(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A01", stock_qty="10.0000")
    wh_headers, _, _ = _create_role_user_headers(
        client, app, username="wh_a01", role_codes=["warehouse"], data_scope=DataScope.COMPANY.value
    )

    result = _mcp_http_call(
        client,
        wh_headers,
        "fulfillment_create_sample_application",
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "warehouse_id": data["warehouse"]["id"],
            "tracking_no": "SF-MCP-DEDUCT-001",
            "logistics_company": "顺丰速运",
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "batch_id": data["batch"]["id"],
                    "quantity": "3.0000",
                    "unit": "kg",
                }
            ],
        },
    )

    with app.app_context():
        batch = db.session.get(InventoryBatch, data["batch"]["id"])
        assert batch is not None
        assert Decimal(batch.stock_qty) == Decimal("10.0000")
    assert result.get("isError") is True


def test_a02a_docker_empty_env_must_not_disable_approval_threshold():
    with patch.dict(os.environ, {"REFUND_APPROVAL_THRESHOLD": ""}):
        assert _resolve_refund_approval_threshold(os.getenv("REFUND_APPROVAL_THRESHOLD")) == Decimal("1000")
    with patch.dict(os.environ, {"REFUND_APPROVAL_THRESHOLD": "   "}):
        assert _resolve_refund_approval_threshold(os.getenv("REFUND_APPROVAL_THRESHOLD")) == Decimal("1000")
    assert _resolve_refund_approval_threshold(None) == Decimal("1000")
    assert _resolve_refund_approval_threshold("0") is None
    assert _resolve_refund_approval_threshold("off") is None
    assert _resolve_refund_approval_threshold("typo") == Decimal("1000")
    assert _resolve_refund_approval_threshold("500") == Decimal("500")

    compose_path = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    compose_text = compose_path.read_text(encoding="utf-8")
    assert "REFUND_APPROVAL_THRESHOLD: ${REFUND_APPROVAL_THRESHOLD:-1000}" in compose_text


def test_a02b_refund_approval_blocks_threshold_splitting(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A02")
    fin_headers, _, _ = _create_role_user_headers(
        client, app, username="fin_a02", role_codes=["finance"], data_scope=DataScope.COMPANY.value
    )

    order = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "PREPAID",
            "paid": True,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "15.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    )

    statuses = []
    for amt in ("999.99", "999.98", "999.97", "0.06"):
        r = client.post(
            "/api/v1/orders/refunds",
            headers=fin_headers,
            json={
                "order_id": order["id"],
                "refund_amount": amt,
                "refund_method": "BANK",
                "refund_kind": "PRICE_DIFF",
                "remark": "拆单绕过测试",
            },
        )
        assert r.status_code == 201, r.get_json()
        statuses.append(r.get_json()["data"]["status"])
    assert "PENDING" in statuses


def test_a03_sales_cannot_hide_gift_orders_or_bypass_cost_via_brush_flag(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A03")
    sales_headers, _, _ = _create_role_user_headers(
        client,
        app,
        username="sales_a03",
        role_codes=["sales"],
        data_scope=DataScope.SELF.value,
        shop_ids=[data["shop"]["id"]],
    )
    sales_cust = _create_customer_for(client, sales_headers, suffix="A03S")

    resp = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": sales_cust["id"],
            "order_type": "BRUSH",
            "is_exclude_stat": 1,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "10.0000", "unit": "kg", "unit_price": "1.00"},
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "20.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "隐藏赠品",
                },
            ],
        },
    )
    assert resp.status_code in (400, 403), f"Sales bypassed cost & gift stats: {resp.get_json()}"


def test_a04_warehouse_cannot_bypass_finance_approval_via_mixed_return_credit_memo(
    client, auth_headers, app
):
    data = _bootstrap_master_data(client, auth_headers, suffix="A04")
    wh_headers, _, _ = _create_role_user_headers(
        client, app, username="wh_a04", role_codes=["warehouse"], data_scope=DataScope.COMPANY.value
    )

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "MONTHLY",
            "paid": False,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "50.0000", "unit": "kg", "unit_price": "100.00"}
            ],
        },
    ).get_json()["data"]
    item_id = order["items"][0]["id"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=wh_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A04-1",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": item_id, "quantity": "1.0000", "unit": "kg"}],
        },
    )
    assert ship.status_code == 201, ship.get_json()

    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=wh_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": data["warehouse"]["id"],
            "auto_store": True,
            "items": [
                {
                    "order_item_id": item_id,
                    "return_qty": "0.0100",
                    "return_type": 1,
                    "quality_status": 3,
                },
                {
                    "order_item_id": item_id,
                    "return_qty": "49.9900",
                    "return_type": 2,
                },
            ],
        },
    )
    order_after = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert ret.status_code >= 400 or Decimal(order_after["receivable_amount"]) >= Decimal("4999.00")


def test_a05_mcp_stdio_masks_dropship_supplier_for_sales(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A05")
    sales_headers, _, _ = _create_role_user_headers(
        client,
        app,
        username="sales_a05",
        role_codes=["sales"],
        data_scope=DataScope.SELF.value,
        shop_ids=[data["shop"]["id"]],
    )
    sales_jwt = sales_headers["Authorization"].split(" ", 1)[1]
    sales_cust = _create_customer_for(client, sales_headers, suffix="A05S")

    order = _post_ok(
        client,
        "/api/v1/orders",
        sales_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": sales_cust["id"],
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "2.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    )
    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": data["supplier"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A05-DS",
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
    assert ship.status_code == 201, ship.get_json()

    req_line = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "order_get_detail", "arguments": {"order_id": order["id"]}},
        }
    )
    stdin = io.StringIO(req_line + "\n")
    stdout = io.StringIO()
    with patch.dict(os.environ, {"ERP_MCP_JWT": sales_jwt}):
        serve_stdio(app, stdin=stdin, stdout=stdout)

    reply = json.loads(stdout.getvalue().strip())
    detail = json.loads(reply["result"]["content"][0]["text"])
    delivery = detail["deliveries"][0]
    assert delivery.get("supplier_id") is None
    assert not delivery.get("supplier_name")


def test_a06_return_disposition_rounding_must_not_mint_phantom_stock(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A06", stock_qty="1.0000")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "g",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "克级小样赠品",
                }
            ],
        },
    ).get_json()["data"]
    item_id = order["items"][0]["id"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A06-1",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": item_id, "quantity": "1.0000", "unit": "g"}],
        },
    )
    assert ship.status_code == 201, ship.get_json()

    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": data["warehouse"]["id"],
            "auto_store": False,
            "items": [{"order_item_id": item_id, "return_qty": "1.0000", "return_type": 1, "quality_status": 1}],
        },
    ).get_json()["data"]
    ret_item_id = ret["items"][0]["id"]

    store = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={
            "status": "STORED",
            "dispositions": [
                {"return_item_id": ret_item_id, "quality_status": 1, "quantity": "0.0500"}
                for _ in range(20)
            ],
        },
    )
    assert store.status_code == 200, store.get_json()

    with app.app_context():
        batch = db.session.get(InventoryBatch, data["batch"]["id"])
        assert batch is not None
        assert Decimal(batch.stock_qty) <= Decimal("1.0000")


def test_a07_same_sku_shipment_must_not_bypass_cap_via_order_fulfill_qty(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A07", stock_qty="100.0000")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "赠品",
                }
            ],
        },
    ).get_json()["data"]
    item_id = order["items"][0]["id"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A07-1",
            "shipping_cost": "10.00",
            "items": [
                {
                    "order_item_id": item_id,
                    "quantity": "50.0000",
                    "unit": "kg",
                    "order_fulfill_qty": "0.5000",
                }
            ],
        },
    )
    assert ship.status_code == 400


def test_a08_inbound_must_not_create_sellable_quarantine_suffix_batch(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A08", stock_qty="1.0000")

    inb = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": data["warehouse"]["id"],
            "sku_id": data["sku"]["id"],
            "supplier_id": data["supplier"]["id"],
            "batch_no": "LOT-A08-DEFECT",
            "qty": "5.0000",
            "purchase_price": "100.0000",
            "expire_date": (date.today() + timedelta(days=10)).isoformat(),
        },
    )
    if inb.status_code in (200, 201):
        deduct = client.post(
            "/api/v1/inventory/fefo-deduct",
            headers=auth_headers,
            json={"warehouse_id": data["warehouse"]["id"], "sku_id": data["sku"]["id"], "qty": "2.0000"},
        )
        allocated_batches = [s["batch_no"] for s in deduct.get_json()["data"]]
        assert "LOT-A08-DEFECT" not in allocated_batches


def test_a09_refund_approval_forbids_self_approval(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A09")
    dual_headers, _, _ = _create_role_user_headers(
        client,
        app,
        username="dual_fin_a09",
        perm_codes=["finance:read", "finance:write", "finance:approve"],
        data_scope=DataScope.COMPANY.value,
    )

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "PREPAID",
            "paid": True,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "15.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    ).get_json()["data"]

    ref = client.post(
        "/api/v1/orders/refunds",
        headers=dual_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "1500.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "reason": "大额折让申请",
        },
    ).get_json()["data"]
    assert ref["status"] == "PENDING"

    approve = client.post(f"/api/v1/orders/refunds/{ref['id']}/approve", headers=dual_headers)
    assert approve.status_code in (400, 403)


def test_a10_inventory_batches_query_must_not_leak_supplier_or_inbound_no_to_sales(
    client, auth_headers, app
):
    data = _bootstrap_master_data(client, auth_headers, suffix="A10")
    sales_headers, _, _ = _create_role_user_headers(
        client, app, username="sales_a10", role_codes=["sales"], data_scope=DataScope.SELF.value
    )

    resp = client.get(
        f"/api/v1/inventory/batches?supplier_id={data['supplier']['id']}",
        headers=sales_headers,
    )
    assert resp.status_code == 403


def test_a11_comp_reissue_guard_cannot_be_bypassed_by_bundling_tiny_gift(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A11")
    sales_headers, _, _ = _create_role_user_headers(
        client,
        app,
        username="sales_a11",
        role_codes=["sales"],
        data_scope=DataScope.SELF.value,
        shop_ids=[data["shop"]["id"]],
    )
    sales_cust = _create_customer_for(client, sales_headers, suffix="A11S")

    resp = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": sales_cust["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "10.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "COMP",
                    "line_reason": "绕过关联原单补发",
                },
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "0.0001",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "占位赠品行",
                },
            ],
        },
    )
    assert resp.status_code == 400


def test_a12_standalone_inventory_deduct_rolls_back_on_idempotency_conflict(
    client, auth_headers, app
):
    data = _bootstrap_master_data(client, auth_headers, suffix="A12", stock_qty="10.0000")

    with app.app_context():
        db.session.add(
            IdempotencyRecord(
                biz_type="inventory_fefo_deduct",
                idempotency_key="audit-race-key-a12",
                biz_id="",
            )
        )
        db.session.commit()

        with pytest.raises(ConflictError):
            InventoryService().deduct_fefo(
                warehouse_id=data["warehouse"]["id"],
                sku_id=data["sku"]["id"],
                qty=Decimal("2.0000"),
                idempotency_key="audit-race-key-a12",
                commit=True,
            )

        db.session.commit()
        batch = db.session.get(InventoryBatch, data["batch"]["id"])
        assert batch is not None
        assert Decimal(batch.stock_qty) == Decimal("10.0000")


def test_a13_scrap_enforces_retry_idempotency(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A13", stock_qty="20.0000")
    payload = {"batch_id": data["batch"]["id"], "qty": "3.0000", "reason": "受潮报废"}

    r1 = client.post("/api/v1/inventory/scrap", headers=auth_headers, json=payload)
    assert r1.status_code == 200
    r2 = client.post("/api/v1/inventory/scrap", headers=auth_headers, json=payload)

    with app.app_context():
        batch = db.session.get(InventoryBatch, data["batch"]["id"])
        assert batch is not None
        assert r2.status_code == 409 or Decimal(batch.stock_qty) == Decimal("17.0000")


def test_a15_mcp_org_list_shops_and_warehouses_succeeds(client, auth_headers):
    _bootstrap_master_data(client, auth_headers, suffix="A15")
    result = _mcp_http_call(client, auth_headers, "org_list_shops_and_warehouses", {})
    assert result.get("isError") is not True


def test_a16_free_gift_line_rejects_refund_only_return_deadlock(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A16")
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "1.0000", "unit": "kg", "unit_price": "200.00"},
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "赠品",
                },
            ],
        },
    ).get_json()["data"]
    gift_item_id = next(i["id"] for i in order["items"] if i["line_type"] == "GIFT")

    resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": data["warehouse"]["id"],
            "items": [{"order_item_id": gift_item_id, "return_qty": "1.0000", "return_type": 2}],
        },
    )
    assert resp.status_code == 400


def test_a17_refund_idempotency_rejects_mismatch_and_allows_retry_after_reject(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A17")
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "PREPAID",
            "paid": True,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "15.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    ).get_json()["data"]

    first = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "200.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "reason": "首次提交",
            "idempotency_key": "audit-idem-a17",
        },
    )
    assert first.status_code == 201

    mismatch = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "200.00",
            "refund_method": "ALIPAY",
            "refund_kind": "OTHER",
            "reason": "参数已变",
            "idempotency_key": "audit-idem-a17",
        },
    )
    assert mismatch.status_code == 409

    pending_payload = {
        "order_id": order["id"],
        "refund_amount": "1500.00",
        "refund_method": "BANK",
        "refund_kind": "PRICE_DIFF",
        "remark": "驳回后立即重提测试",
    }
    p1 = client.post("/api/v1/orders/refunds", headers=auth_headers, json=pending_payload)
    assert p1.status_code == 201
    p1_data = p1.get_json()["data"]
    assert p1_data["status"] == "PENDING"
    rej = client.post(
        f"/api/v1/orders/refunds/{p1_data['id']}/reject",
        headers=auth_headers,
        json={"reason": "先驳回"},
    )
    assert rej.status_code == 200
    p2 = client.post("/api/v1/orders/refunds", headers=auth_headers, json=pending_payload)
    assert p2.status_code == 201, p2.get_json()
    assert p2.get_json()["data"]["id"] != p1_data["id"]


def test_a18_confirmed_statement_preserves_isolated_cash_refund_and_logs_audit(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A18")
    o1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "MONTHLY",
            "paid": False,
            "idempotency_key": "audit-a18-o1",
            "items": [{"sku_id": data["sku"]["id"], "quantity": "5.0000", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    o2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "MONTHLY",
            "paid": False,
            "idempotency_key": "audit-a18-o2",
            "items": [{"sku_id": data["sku"]["id"], "quantity": "5.0000", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]

    period = date.today().strftime("%Y-%m")
    gen = _post_ok(
        client,
        "/api/v1/orders/statements/generate",
        auth_headers,
        {"period": period, "customer_id": data["customer"]["id"]},
    )
    st_id = gen["statements"][0]["id"]
    assert client.patch(f"/api/v1/orders/statements/{st_id}/confirm", headers=auth_headers).status_code == 200
    settle_resp = client.post(
        f"/api/v1/orders/statements/{st_id}/settle",
        headers=auth_headers,
        json={"pay_amount": "1500.00", "pay_method": "BANK"},
    )
    assert settle_resp.status_code == 200, settle_resp.get_json()

    r_cash = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": o1["id"],
            "refund_amount": "400.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "reason": "出账后现金退款",
        },
    )
    assert r_cash.status_code == 201

    r_adj = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "amount": "100.00",
            "adjust_kind": "PRICE_DIFF",
            "reason": "出账后小额折让",
        },
    )
    assert r_adj.status_code == 201

    with app.app_context():
        st = db.session.get(MonthlyStatement, st_id)
        assert st is not None
        assert Decimal(st.paid_amount) == Decimal("1500.00")
        recalc_log = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "finance",
                AuditLog.action == "recalculate_monthly_statement",
                AuditLog.biz_id == str(st_id),
            )
        ).first()
        assert recalc_log is not None
        detail = json.loads(recalc_log.detail_json or "{}")
        assert "before" in detail and "after" in detail


def test_a21_audit_logs_preserve_operator_and_mcp_stdio_trace_id(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A21")
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "PREPAID",
            "paid": True,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "15.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    ).get_json()["data"]

    with app.app_context():
        emp = db.session.scalars(select(Employee)).first()
        assert emp is not None
        ctx = RequestContext(
            user_id=1,
            employee_id=int(emp.id),
            username="admin",
            is_super_admin=True,
            data_scope=DataScope.COMPANY.value,
            permissions=frozenset({"*"}),
        )
        res = FinanceService().record_refund(
            payload=RefundCreateSchema(
                order_id=order["id"],
                refund_amount=Decimal("1200.00"),
                refund_method="BANK",
                refund_kind=RefundKind.PRICE_DIFF,
                remark="非HTTP服务调用审批测试",
            ),
            ctx=ctx,
        )
        log = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "finance",
                AuditLog.action == "apply_refund_pending",
                AuditLog.biz_id == str(res["id"]),
            )
        ).first()
        assert log is not None
        assert log.operator_id == int(emp.id)

    unbound_headers, unbound_uid, unbound_emp = _create_role_user_headers(
        client,
        app,
        username="unbound_admin_a21",
        is_super_admin=1,
        with_employee=False,
    )
    assert unbound_emp is None
    unbound_jwt = unbound_headers["Authorization"].split(" ", 1)[1]
    req_line = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "fulfillment_create_sample_application",
                "arguments": {
                    "shop_id": data["shop"]["id"],
                    "customer_id": data["customer"]["id"],
                    "items": [{"sku_id": data["sku"]["id"], "quantity": "1.0000", "unit": "kg"}],
                },
            },
        }
    )
    stdin = io.StringIO(req_line + "\n")
    stdout = io.StringIO()
    with patch.dict(os.environ, {"ERP_MCP_JWT": unbound_jwt}):
        serve_stdio(app, stdin=stdin, stdout=stdout)
    reply = json.loads(stdout.getvalue().strip())
    assert reply["result"].get("isError") is not True
    sample_id = json.loads(reply["result"]["content"][0]["text"])["id"]
    with app.app_context():
        smp_log = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "fulfillment",
                AuditLog.action == "create_sample",
                AuditLog.biz_id == str(sample_id),
            )
        ).first()
        assert smp_log is not None
        assert smp_log.trace_id
        smp_detail = json.loads(smp_log.detail_json or "{}")
        assert smp_detail.get("operator_user_id") == unbound_uid
        assert smp_detail.get("operator_username") == "unbound_admin_a21"


def test_a06_multi_return_cumulative_stock_cap_blocks_phantom_restock(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A06M", stock_qty="1.0000")
    order = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "g",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "分次退回克级赠品",
                }
            ],
        },
    )
    item_id = order["items"][0]["id"]
    _post_ok(
        client,
        "/api/v1/fulfillment/deliveries",
        auth_headers,
        {
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A06M-1",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": item_id, "quantity": "1.0000", "unit": "g"}],
        },
    )
    for idx in range(20):
        _post_ok(
            client,
            "/api/v1/fulfillment/returns",
            auth_headers,
            {
                "order_id": order["id"],
                "warehouse_id": data["warehouse"]["id"],
                "auto_store": True,
                "idempotency_key": f"a06m-ret-{idx}",
                "items": [
                    {
                        "order_item_id": item_id,
                        "return_qty": "0.0500",
                        "return_type": 1,
                        "quality_status": 1,
                    }
                ],
            },
        )
    with app.app_context():
        batch = db.session.get(InventoryBatch, data["batch"]["id"])
        assert batch is not None
        assert Decimal(batch.stock_qty) <= Decimal("1.0000")


def test_a07_substituted_sku_return_preserves_delivery_stock_ratio(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A07S", stock_qty="20.0000")
    sub_sku = _post_ok(
        client,
        "/api/v1/products/skus",
        auth_headers,
        {
            "product_id": data["spu"]["id"],
            "sku_code": "SKU-A07S-SUB",
            "package_size": "1kg/袋",
            "base_unit": "kg",
            "aux_unit": "袋",
            "unit_conversion": "1.0000",
        },
    )
    sub_batch = _post_ok(
        client,
        "/api/v1/inventory/inbound",
        auth_headers,
        {
            "warehouse_id": data["warehouse"]["id"],
            "sku_id": sub_sku["id"],
            "supplier_id": data["supplier"]["id"],
            "batch_no": "LOT-A07S-SUB",
            "qty": "10.0000",
            "purchase_price": "80.0000",
            "expire_date": (date.today() + timedelta(days=180)).isoformat(),
        },
    )
    order = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "1.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    )
    item_id = order["items"][0]["id"]
    _post_ok(
        client,
        "/api/v1/fulfillment/deliveries",
        auth_headers,
        {
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A07S-1",
            "shipping_cost": "10.00",
            "items": [
                {
                    "order_item_id": item_id,
                    "sku_id": sub_sku["id"],
                    "quantity": "2.0000",
                    "unit": "kg",
                    "order_fulfill_qty": "1.0000",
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
            "warehouse_id": data["warehouse"]["id"],
            "auto_store": True,
            "items": [
                {"order_item_id": item_id, "return_qty": "0.5000", "return_type": 1, "quality_status": 1}
            ],
        },
    )
    with app.app_context():
        b_sub = db.session.get(InventoryBatch, sub_batch["id"])
        assert b_sub is not None
        assert Decimal(b_sub.stock_qty) == Decimal("9.0000")


def test_a11_source_order_blocks_cancel_delete_and_chain_reissue(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A11C")
    src = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "2.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    )
    reissue = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "source_order_id": src["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "COMP",
                    "line_reason": "破损补发",
                }
            ],
        },
    )
    chain = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "source_order_id": reissue["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "COMP",
                    "line_reason": "套娃补发",
                }
            ],
        },
    )
    assert chain.status_code == 400

    assert client.patch(f"/api/v1/orders/{src['id']}/cancel", headers=auth_headers).status_code == 400
    assert client.delete(f"/api/v1/orders/{src['id']}", headers=auth_headers).status_code == 400


def test_a13_sample_and_auto_store_return_enforce_idempotency(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="A13S", stock_qty="20.0000")
    smp_payload = {
        "shop_id": data["shop"]["id"],
        "customer_id": data["customer"]["id"],
        "warehouse_id": data["warehouse"]["id"],
        "logistics_company": "顺丰速运",
        "tracking_no": "SF-SMP-IDEM-1",
        "idempotency_key": "smp-idem-key-1",
        "items": [{"sku_id": data["sku"]["id"], "quantity": "2.0000", "unit": "kg"}],
    }
    s1 = client.post("/api/v1/fulfillment/samples", headers=auth_headers, json=smp_payload)
    assert s1.status_code == 201, s1.get_json()
    s2 = client.post("/api/v1/fulfillment/samples", headers=auth_headers, json=smp_payload)
    assert s2.status_code == 201, s2.get_json()
    assert s2.get_json()["data"]["id"] == s1.get_json()["data"]["id"]
    assert s2.get_json()["data"].get("idempotent_replay") is True
    with app.app_context():
        b = db.session.get(InventoryBatch, data["batch"]["id"])
        assert Decimal(b.stock_qty) == Decimal("18.0000")


def test_a16_pure_zero_yuan_gift_order_auto_settled_prepaid(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A16G")
    gift_order = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "MONTHLY",
            "paid": False,
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "纯赠品单",
                }
            ],
        },
    )
    assert gift_order["settlement_type"] == "PREPAID"
    assert int(gift_order["pay_status"]) == 1
    assert gift_order["due_date"] is None


def test_a18b_gift_summary_deducts_good_restock_returns(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A18G", stock_qty="20.0000")
    order = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "2.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "退回赠品成本抵扣测试",
                }
            ],
        },
    )
    item_id = order["items"][0]["id"]
    _post_ok(
        client,
        "/api/v1/fulfillment/deliveries",
        auth_headers,
        {
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A18G-1",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": item_id, "quantity": "2.0000", "unit": "kg"}],
        },
    )
    _post_ok(
        client,
        "/api/v1/fulfillment/returns",
        auth_headers,
        {
            "order_id": order["id"],
            "warehouse_id": data["warehouse"]["id"],
            "auto_store": True,
            "items": [
                {"order_item_id": item_id, "return_qty": "2.0000", "return_type": 1, "quality_status": 1}
            ],
        },
    )
    summary = client.get(
        f"/api/v1/reports/gift-summary?shop_id={data['shop']['id']}",
        headers=auth_headers,
    )
    assert summary.status_code == 200, summary.get_json()
    sdata = summary.get_json()["data"]
    assert Decimal(sdata["summary"]["total_cost"]) == Decimal("0.00")


def test_a19_rbac_self_shop_purchaser_and_inventory_log_scope(client, auth_headers, app):
    data_a = _bootstrap_master_data(client, auth_headers, suffix="A19A", stock_qty="20.0000")
    shop_b = _post_ok(
        client,
        "/api/v1/org/shops",
        auth_headers,
        {"entity_id": data_a["entity"]["id"], "shop_name": "店铺-A19B", "platform": "OFFLINE"},
    )
    sales_a, _, _ = _create_role_user_headers(
        client,
        app,
        username="sales_a19_a",
        role_codes=["sales"],
        data_scope=DataScope.SELF.value,
        shop_ids=[data_a["shop"]["id"]],
    )
    sales_b, _, _ = _create_role_user_headers(
        client,
        app,
        username="sales_a19_b",
        role_codes=["sales"],
        data_scope=DataScope.SELF.value,
        shop_ids=[shop_b["id"]],
    )
    purchaser_h, _, _ = _create_role_user_headers(
        client,
        app,
        username="purchaser_a19",
        role_codes=["purchaser"],
        data_scope=DataScope.COMPANY.value,
    )

    cust_a = _create_customer_for(client, sales_a, suffix="A19CA")
    cross_shop = client.post(
        "/api/v1/orders",
        headers=sales_a,
        json={
            "shop_id": shop_b["id"],
            "customer_id": cust_a["id"],
            "items": [{"sku_id": data_a["sku"]["id"], "quantity": "1.0000", "unit": "kg", "unit_price": "200.00"}],
        },
    )
    assert cross_shop.status_code == 403

    order_a = _post_ok(
        client,
        "/api/v1/orders",
        sales_a,
        {
            "shop_id": data_a["shop"]["id"],
            "customer_id": cust_a["id"],
            "items": [{"sku_id": data_a["sku"]["id"], "quantity": "1.0000", "unit": "kg", "unit_price": "200.00"}],
        },
    )
    _post_ok(
        client,
        "/api/v1/fulfillment/deliveries",
        auth_headers,
        {
            "order_id": order_a["id"],
            "delivery_type": "SELF",
            "warehouse_id": data_a["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A19-1",
            "shipping_cost": "10.00",
        },
    )
    logs_b = client.get(
        f"/api/v1/inventory/logs?batch_id={data_a['batch']['id']}",
        headers=sales_b,
    ).get_json()["data"]
    assert all(
        not (l["ref_type"] == "ORDER" and l["ref_id"] == order_a["id"])
        for l in logs_b
    )

    assert client.get("/api/v1/orders", headers=purchaser_h).status_code == 403
    assert client.get(f"/api/v1/orders/{order_a['id']}", headers=purchaser_h).status_code == 403
    mcp_res = _mcp_http_call(client, purchaser_h, "order_list", {})
    assert mcp_res.get("isError") is True
    inb_denied = client.post(
        "/api/v1/inventory/scrap",
        headers=purchaser_h,
        json={"batch_id": data_a["batch"]["id"], "qty": "1.0000", "reason": "越权报废"},
    )
    assert inb_denied.status_code == 403


def test_a20_substitute_sku_unconvertible_unit_and_manual_fefo_ref_type(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="A20", stock_qty="20.0000")
    sub_sku = _post_ok(
        client,
        "/api/v1/products/skus",
        auth_headers,
        {
            "product_id": data["spu"]["id"],
            "sku_code": "SKU-A20-SUB",
            "package_size": "1kg/袋",
            "base_unit": "kg",
        },
    )
    _post_ok(
        client,
        "/api/v1/inventory/inbound",
        auth_headers,
        {
            "warehouse_id": data["warehouse"]["id"],
            "sku_id": sub_sku["id"],
            "supplier_id": data["supplier"]["id"],
            "batch_no": "LOT-A20-SUB",
            "qty": "10.0000",
            "purchase_price": "80.0000",
            "expire_date": (date.today() + timedelta(days=180)).isoformat(),
        },
    )
    order = _post_ok(
        client,
        "/api/v1/orders",
        auth_headers,
        {
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "1.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    )
    bad_ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-A20-1",
            "shipping_cost": "10.00",
            "mark_completed": True,
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "sku_id": sub_sku["id"],
                    "quantity": "1.0000",
                    "unit": "桶",
                }
            ],
        },
    )
    assert bad_ship.status_code == 400

    bad_fefo = client.post(
        "/api/v1/inventory/fefo-deduct",
        headers=auth_headers,
        json={
            "warehouse_id": data["warehouse"]["id"],
            "sku_id": data["sku"]["id"],
            "qty": "1.0000",
            "ref_type": "SAMPLE",
            "ref_id": 999,
        },
    )
    assert bad_fefo.status_code == 422


def test_cleared_negative_stock_blocked_and_multi_line_gift_ship_rolls_back(client, auth_headers, app):
    data = _bootstrap_master_data(client, auth_headers, suffix="CLR1", stock_qty="5.0000")
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "3.0000", "unit": "kg", "unit_price": "200.00"},
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "4.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                    "line_reason": "赠品超库存测试",
                },
            ],
        },
    ).get_json()["data"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "SELF",
            "warehouse_id": data["warehouse"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-CLR1-1",
            "shipping_cost": "10.00",
            "items": [
                {"order_item_id": order["items"][0]["id"], "quantity": "3.0000", "unit": "kg"},
                {"order_item_id": order["items"][1]["id"], "quantity": "4.0000", "unit": "kg"},
            ],
        },
    )
    assert ship.status_code == 409

    with app.app_context():
        batch = db.session.get(InventoryBatch, data["batch"]["id"])
        assert batch is not None
        assert Decimal(batch.stock_qty) == Decimal("5.0000")
        assert Decimal(batch.available_qty) == Decimal("5.0000")
        out_logs = db.session.scalars(
            select(InventoryLog).where(
                InventoryLog.batch_id == batch.id,
                InventoryLog.type == "OUT",
            )
        ).all()
        assert len(out_logs) == 0


def test_cleared_gift_line_blocks_nonzero_price_and_missing_reason(client, auth_headers):
    data = _bootstrap_master_data(client, auth_headers, suffix="CLR2")

    bad_price = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "50.00",
                    "line_type": "GIFT",
                    "line_reason": "非法定价赠品",
                }
            ],
        },
    )
    assert bad_price.status_code == 422

    missing_reason = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "items": [
                {
                    "sku_id": data["sku"]["id"],
                    "quantity": "1.0000",
                    "unit": "kg",
                    "unit_price": "0.00",
                    "line_type": "GIFT",
                }
            ],
        },
    )
    assert missing_reason.status_code == 422


def test_cleared_refund_and_statement_enforce_shop_and_self_data_scope_idor(
    client, auth_headers, app
):
    data_a = _bootstrap_master_data(client, auth_headers, suffix="CLRA")
    shop_b = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": data_a["entity"]["id"], "shop_name": "店铺-CLRB", "platform": "TMALL"},
    ).get_json()["data"]

    shop_b_fin, _, _ = _create_role_user_headers(
        client,
        app,
        username="shopb_fin",
        perm_codes=["finance:read", "finance:write", "finance:approve"],
        data_scope=DataScope.SHOP.value,
        shop_ids=[shop_b["id"]],
    )

    order_a = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data_a["shop"]["id"],
            "customer_id": data_a["customer"]["id"],
            "settlement_type": "PREPAID",
            "paid": True,
            "items": [
                {"sku_id": data_a["sku"]["id"], "quantity": "10.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    ).get_json()["data"]

    r_ref = client.post(
        "/api/v1/orders/refunds",
        headers=shop_b_fin,
        json={
            "order_id": order_a["id"],
            "refund_amount": "100.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "reason": "跨店退款越权测试",
        },
    )
    assert r_ref.status_code == 403
    assert client.get("/api/v1/orders/statements", headers=shop_b_fin).status_code == 403


def test_cleared_pending_refund_blocks_order_cancel_and_failed_approve_rolls_back(
    client, auth_headers, app
):
    data = _bootstrap_master_data(client, auth_headers, suffix="CLR4")
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": data["shop"]["id"],
            "customer_id": data["customer"]["id"],
            "settlement_type": "PREPAID",
            "paid": True,
            "items": [
                {"sku_id": data["sku"]["id"], "quantity": "10.0000", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    ).get_json()["data"]

    ref = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "1500.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "reason": "大额待审退款",
        },
    ).get_json()["data"]
    assert ref["status"] == "PENDING"

    cancel_resp = client.patch(f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers)
    assert cancel_resp.status_code == 400

    client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "800.00",
            "refund_method": "BANK",
            "refund_kind": "PRICE_DIFF",
            "reason": "先退800",
        },
    )
    bad_approve = client.post(f"/api/v1/orders/refunds/{ref['id']}/approve", headers=auth_headers)
    assert bad_approve.status_code == 400

    with app.app_context():
        r_row = db.session.get(Refund, ref["id"])
        assert r_row is not None
        assert r_row.status == "PENDING"
        approve_audits = db.session.scalars(
            select(AuditLog).where(
                AuditLog.module == "finance",
                AuditLog.action == "approve_refund",
                AuditLog.biz_id == str(ref["id"]),
            )
        ).all()
        assert len(approve_audits) == 0
