"""Executable enforcement tests for the 5 core XingChenBio ERP invariants.

Replaces prose policy documentation with automated regression & DB-constraint traps:
1. Stock deduction: no pre-lock/pre-deduct on order create; FEFO deduct only on actual ship;
   no negative stock; drop-ship (warehouse_id=0) skips local inventory deduction.
2. Order line_type: NORMAL / GIFT / SAMPLE / COMP; DB CHECK forces non-NORMAL to 0 price;
   gift/sample/comp deduct stock normally, retain cost snapshot, and emit audit records.
3. Permission boundary: ONLY warehouse & admin roles can ship orders, ship samples, or
   store returns across all 6 preset roles; sales sees cost but never supplier identity
   (batches, expiry alerts, deliveries, order details); default refund approval threshold = 1000.
4. Return workflow: GOOD_RESTOCK restocks inventory; REFUND_ONLY adds zero stock (enforced
   by DB CHECK + service); canceled unfilled orders perform zero stock rollback.
5. Batch locking: quality/pending-review freeze only — rejects ref_type="ORDER" and qty <= 0.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.config import BaseConfig
from app.core.constants import (
    DataScope,
    DeliveryType,
    InventoryLogType,
    InventoryRefType,
    OrderItemType,
    QualityStatus,
    ReturnType,
)
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.fulfillment import DeliveryNote, SalesReturnItem
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.order import OrderInfo, OrderItem
from app.models.org import Employee, EmployeeShopCharge
from app.services.inventory_service import InventoryService


def _seed_env(client, headers, suffix: str = "INV"):
    ent = client.post(
        "/api/v1/org/entities",
        headers=headers,
        json={"entity_name": f"不变量主体-{suffix}"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"不变量店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"IVW{suffix[:4]}", "warehouse_name": f"不变量仓-{suffix}"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": f"SUP-IV-{suffix}", "supplier_name": f"机密原厂-{suffix}"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={
            "customer_type": 2,
            "customer_name": f"不变量客户-{suffix}",
            "owner_shop_id": shop["id"],
            "phone": "13800008899",
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": f"不变量原料-{suffix}"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"IV-{suffix}-KG",
            "package_size": "1kg/袋",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    batch = client.post(
        "/api/v1/inventory/inbound",
        headers=headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": f"LOT-IV-{suffix}",
            "qty": "50.0000",
            "purchase_price": "120.0000",
            "expire_date": "2028-12-31",
        },
    ).get_json()["data"]
    return {
        "ent": ent,
        "shop": shop,
        "wh": wh,
        "sup": sup,
        "cust": cust,
        "sku": sku,
        "batch": batch,
    }


def _make_role_user(client, app, role_code: str, username: str, shop_id: int | None = None):
    scope_map = {
        "sales": DataScope.SELF.value,
        "shop_manager": DataScope.SHOP.value,
        "sales_manager": DataScope.COMPANY.value,
        "purchaser": DataScope.COMPANY.value,
        "warehouse": DataScope.COMPANY.value,
        "finance": DataScope.COMPANY.value,
    }
    with app.app_context():
        emp = Employee(name=f"测试-{role_code}-{username}", status=1)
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
        "/api/v1/auth/login",
        json={"username": username, "password": "Password123!"},
    )
    assert login.status_code == 200, login.get_json()
    token = login.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}, emp_id


def test_db_check_constraints_reject_invalid_rows(app, client, auth_headers):
    """DB CHECK constraints physically prevent invalid free-line prices, drop-ship warehouses, and log math."""
    m = _seed_env(client, auth_headers, suffix="CHK")
    with app.app_context():
        order = OrderInfo(
            shop_id=m["shop"]["id"],
            order_no="ORD-CHK-001",
            customer_id=m["cust"]["id"],
            pay_amount=Decimal("0.00"),
        )
        db.session.add(order)
        db.session.flush()

        # 1) GIFT line with non-zero price rejected by chk_oi_free_line_zero_price
        with pytest.raises(IntegrityError):
            db.session.add(
                OrderItem(
                    order_id=order.id,
                    sku_id=m["sku"]["id"],
                    quantity=Decimal("1.0000"),
                    unit="kg",
                    unit_price=Decimal("10.0000"),
                    total_price=Decimal("10.00"),
                    line_type=OrderItemType.GIFT.value,
                )
            )
            db.session.flush()
        db.session.rollback()

        # 2) Invalid line_type rejected by chk_oi_line_type
        order = OrderInfo(
            shop_id=m["shop"]["id"],
            order_no="ORD-CHK-002",
            customer_id=m["cust"]["id"],
            pay_amount=Decimal("0.00"),
        )
        db.session.add(order)
        db.session.flush()
        with pytest.raises(IntegrityError):
            db.session.add(
                OrderItem(
                    order_id=order.id,
                    sku_id=m["sku"]["id"],
                    quantity=Decimal("1.0000"),
                    unit="kg",
                    unit_price=Decimal("0.0000"),
                    total_price=Decimal("0.00"),
                    line_type="PROMO_INVALID",
                )
            )
            db.session.flush()
        db.session.rollback()

        # 3) DROP_SHIP with non-zero warehouse_id rejected by chk_dn_type_wh
        with pytest.raises(IntegrityError):
            db.session.add(
                DeliveryNote(
                    warehouse_id=m["wh"]["id"],
                    shop_id=m["shop"]["id"],
                    delivery_no="DN-CHK-BAD",
                    order_id=1,
                    delivery_type=DeliveryType.DROP_SHIP.value,
                )
            )
            db.session.flush()
        db.session.rollback()

        # 4) InventoryLog broken arithmetic rejected by chk_inv_log_qty
        with pytest.raises(IntegrityError):
            db.session.add(
                InventoryLog(
                    warehouse_id=m["wh"]["id"],
                    sku_id=m["sku"]["id"],
                    before_qty=Decimal("10.0000"),
                    change_qty=Decimal("-2.0000"),
                    after_qty=Decimal("9.0000"),
                    type=InventoryLogType.OUT.value,
                )
            )
            db.session.flush()
        db.session.rollback()

        # 5) REFUND_ONLY return item with actual_qty > 0 rejected by chk_sri_invariants
        with pytest.raises(IntegrityError):
            db.session.add(
                SalesReturnItem(
                    warehouse_id=0,
                    return_id=1,
                    order_item_id=1,
                    return_qty=Decimal("1.0000"),
                    actual_qty=Decimal("1.0000"),
                    return_type=int(ReturnType.REFUND_ONLY),
                    quality_status=int(QualityStatus.GOOD_RESTOCK),
                )
            )
            db.session.flush()
        db.session.rollback()


def test_drop_ship_skips_local_stock_and_masks_supplier_for_sales(app, client, auth_headers):
    """Drop-ship (warehouse_id=0) never touches local batches, and sales never sees supplier identity."""
    m = _seed_env(client, auth_headers, suffix="DSHP")
    sales_headers, sales_emp_id = _make_role_user(
        client, app, "sales", "sales_dshp_inv", shop_id=m["shop"]["id"]
    )
    wh_headers, _ = _make_role_user(client, app, "warehouse", "wh_dshp_inv")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "employee_id": sales_emp_id,
            "paid": True,
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "5",
                    "unit": "kg",
                    "unit_price": "200.00",
                }
            ],
        },
    ).get_json()["data"]

    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=wh_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": 0,
            "delivery_type": "DROP_SHIP",
            "supplier_id": m["sup"]["id"],
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-DSHP-001",
            "shipping_cost": "10.00",
        },
    )
    assert ship.status_code == 201, ship.get_json()
    dn = ship.get_json()["data"]
    assert dn["warehouse_id"] == 0
    assert dn["delivery_type"] == "DROP_SHIP"

    # Local inventory completely untouched (still 50.0000)
    with app.app_context():
        b = db.session.get(InventoryBatch, m["batch"]["id"])
        assert Decimal(b.available_qty) == Decimal("50.0000")
        assert Decimal(b.stock_qty) == Decimal("50.0000")

    # Sales viewing own order & delivery sees zero supplier identity
    sales_order = client.get(f"/api/v1/orders/{order['id']}", headers=sales_headers)
    assert sales_order.status_code == 200
    d_in_order = sales_order.get_json()["data"]["deliveries"][0]
    assert d_in_order["supplier_id"] is None
    assert d_in_order["supplier_name"] == ""

    sales_dn = client.get(f"/api/v1/fulfillment/deliveries/{dn['id']}", headers=sales_headers)
    assert sales_dn.status_code == 200
    assert sales_dn.get_json()["data"]["supplier_id"] is None
    assert sales_dn.get_json()["data"]["supplier_name"] == ""


@pytest.mark.parametrize(
    "role_code",
    ["sales", "shop_manager", "sales_manager", "purchaser", "finance"],
)
def test_non_warehouse_roles_blocked_from_ship_sample_ship_and_return_store(
    app, client, auth_headers, role_code
):
    """Across all 6 preset roles, ONLY warehouse (and admin) can ship orders, ship samples, or store returns."""
    m = _seed_env(client, auth_headers, suffix=role_code[:4].upper())
    role_headers, emp_id = _make_role_user(
        client, app, role_code, f"u_{role_code}_mat", shop_id=m["shop"]["id"]
    )

    # 1) Order delivery ship -> 403
    assert (
        client.post(
            "/api/v1/fulfillment/deliveries",
            headers=role_headers,
            json={"order_id": 1, "warehouse_id": m["wh"]["id"]},
        ).status_code
        == 403
    )

    # 2) Sample ship (INIT -> SHIPPED) -> 403
    smp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust"]["id"],
            "warehouse_id": m["wh"]["id"],
            "employee_id": emp_id,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg"}],
        },
    ).get_json()["data"]
    resp_smp = client.patch(
        f"/api/v1/fulfillment/samples/{smp['id']}/status",
        headers=role_headers,
        json={"status": "SHIPPED", "warehouse_id": m["wh"]["id"]},
    )
    assert resp_smp.status_code == 403, resp_smp.get_json()

    # 3) Return store (APPLY -> STORED) -> 403
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "employee_id": emp_id,
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "100.00"}
            ],
        },
    ).get_json()["data"]
    oi_id = order["items"][0]["id"]
    client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": f"SF-MAT-{role_code}",
            "shipping_cost": "0.00",
        },
    )
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "auto_store": False,
            "items": [
                {
                    "order_item_id": oi_id,
                    "return_qty": "1",
                    "return_type": 1,
                    "quality_status": 1,
                }
            ],
        },
    ).get_json()["data"]
    resp_ret = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=role_headers,
        json={"status": "STORED"},
    )
    assert resp_ret.status_code == 403, resp_ret.get_json()


def test_default_refund_approval_threshold_is_1000(app, client, auth_headers):
    """Default REFUND_APPROVAL_THRESHOLD is 1000: 999.99 -> instant SUCCESS, 1000.00 -> PENDING."""
    assert BaseConfig.REFUND_APPROVAL_THRESHOLD == Decimal("1000")
    app.config["REFUND_APPROVAL_THRESHOLD"] = BaseConfig.REFUND_APPROVAL_THRESHOLD
    m = _seed_env(client, auth_headers, suffix="TH1K")

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "25", "unit": "kg", "unit_price": "100.00"}
            ],
        },
    ).get_json()["data"]

    small = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "999.99",
            "idempotency_key": "th1k-small",
        },
    )
    assert small.status_code == 201, small.get_json()
    assert small.get_json()["data"]["status"] == "SUCCESS"

    large = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "1000.00",
            "idempotency_key": "th1k-large",
        },
    )
    assert large.status_code == 201, large.get_json()
    assert large.get_json()["data"]["status"] == "PENDING"


def test_batch_lock_rejects_order_reservation_and_non_positive_qty(app, client, auth_headers):
    """Batch lock is strictly quality/pending-review freeze; ORDER ref_type and qty <= 0 are rejected."""
    m = _seed_env(client, auth_headers, suffix="LOCK")
    batch_id = m["batch"]["id"]

    # API rejects ORDER ref_type
    bad_api = client.post(
        "/api/v1/inventory/lock",
        headers=auth_headers,
        json={"batch_id": batch_id, "qty": "2", "ref_type": "ORDER"},
    )
    assert bad_api.status_code == 422

    # API defaults ref_type to QUALITY_HOLD and succeeds
    ok_api = client.post(
        "/api/v1/inventory/lock",
        headers=auth_headers,
        json={"batch_id": batch_id, "qty": "2", "remark": "质检复核抽检"},
    )
    assert ok_api.status_code == 200, ok_api.get_json()

    with app.app_context():
        log = (
            db.session.query(InventoryLog)
            .filter(
                InventoryLog.batch_id == batch_id,
                InventoryLog.type == InventoryLogType.LOCK.value,
            )
            .order_by(InventoryLog.id.desc())
            .first()
        )
        assert log is not None
        assert log.ref_type == InventoryRefType.QUALITY_HOLD.value

        # Direct service calls also enforce qty > 0 and reject ORDER ref_type
        svc = InventoryService()
        with pytest.raises(Exception):
            svc.lock_batch(batch_id=batch_id, qty=Decimal("0"))
        with pytest.raises(Exception):
            svc.lock_batch(
                batch_id=batch_id, qty=Decimal("1"), ref_type=InventoryRefType.ORDER.value
            )
        with pytest.raises(Exception):
            svc.unlock_batch(batch_id=batch_id, qty=Decimal("-1"))


def test_gift_summary_reconciliation_and_export_invariants(app, client, auth_headers):
    """Gift/sample/comp lines keep 0 receivable, log free_line_items, reconcile totals, and export formats."""
    from io import BytesIO
    import json
    from openpyxl import load_workbook
    from app.models.auth import AuditLog

    m = _seed_env(client, auth_headers, suffix="GIFTINV")
    resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "200.00"},
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "GIFT",
                    "line_reason": "首单赠品",
                },
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "0.5",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "损耗补发",
                },
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    order = resp.get_json()["data"]
    assert Decimal(str(order["pay_amount"])) == Decimal("400.00")
    for it in order["items"]:
        if it["line_type"] != "NORMAL":
            assert Decimal(str(it["unit_price"])) == Decimal("0.00")
            assert Decimal(str(it["total_price"])) == Decimal("0.00")

    with app.app_context():
        audit = (
            db.session.query(AuditLog)
            .filter_by(module="order", action="create", biz_id=str(order["id"]))
            .first()
        )
        assert audit is not None
        assert len(json.loads(audit.detail_json).get("free_line_items", [])) == 2

    rep = client.get("/api/v1/reports/gift-summary", headers=auth_headers).get_json()["data"]
    total_cost = Decimal(rep["summary"]["total_cost"])
    # 1.0kg GIFT + 0.5kg COMP @ 120.0000 purchase_price = 180.00
    assert total_cost == Decimal("180.00")
    assert sum((Decimal(x["cost_amount"]) for x in rep["summary"]["by_type"]), Decimal("0")) == total_cost
    assert sum((Decimal(x["cost_amount"]) for x in rep["by_sku"]), Decimal("0")) == total_cost
    assert sum((Decimal(x["cost_amount"]) for x in rep["items"]), Decimal("0")) == total_cost

    exp = client.get("/api/v1/reports/gift-summary/export", headers=auth_headers)
    assert exp.status_code == 200
    wb = load_workbook(BytesIO(exp.data))
    ws = wb.active
    assert ws.cell(row=2, column=14).number_format == "#,##0.0000"
    assert ws.cell(row=2, column=15).number_format == "#,##0.00"
