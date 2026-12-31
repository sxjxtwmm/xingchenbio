"""采购退供出库 + 供应商索赔台账回归（2026-12-23 老板确认）。

口径：
- 退供单 待审批 -> 已批准 -> 已出库 -> 供应商签收 -> 结案；未批准不能出库；
- 出库按指定批次扣实物库存（隔离锁定量优先），写 PURCHASE_RETURN 流水与成本快照；
- 索赔支持关联退货/采购单，也支持“货不退仅扣款”，可分次核销、超额拦截；
- 采购/仓管可发起与出库，但审批、索赔核销仅财务/管理员。
"""

from __future__ import annotations

from decimal import Decimal

from app.core.constants import DataScope
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.inventory import InventoryBatch, InventoryLog
from app.models.org import Employee
from app.models.purchase import PurchaseOrder, PurchaseOrderItem


def _setup_stock(client, headers, *, qty="100.0000", price="100.0000"):
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": "PRWH", "warehouse_name": "退供测试仓"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": "SUP-PR-1", "supplier_name": "退供供应商"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": "退供原料", "cas_no": "4444-55-6"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "PR-KG-01",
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
            "batch_no": "B-PR-01",
            "qty": qty,
            "purchase_price": price,
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()
    return wh, sup, sku


def _batch_id(app, batch_no="B-PR-01"):
    with app.app_context():
        return db.session.query(InventoryBatch.id).filter_by(batch_no=batch_no).scalar()


def _create_return(client, headers, *, sup_id, wh_id, sku_id, batch_id, qty="10"):
    return client.post(
        "/api/v1/purchases/returns",
        headers=headers,
        json={
            "supplier_id": sup_id,
            "warehouse_id": wh_id,
            "return_reason": "到货含量不合格，整批退回",
            "items": [
                {
                    "sku_id": sku_id,
                    "batch_id": batch_id,
                    "quantity": qty,
                    "unit": "kg",
                    "reason": "检测不合格",
                }
            ],
        },
    )


def test_return_approval_ship_receive_close_and_claim_settlement(
    client, auth_headers, app
):
    wh, sup, sku = _setup_stock(client, auth_headers)
    bid = _batch_id(app)

    created = _create_return(
        client, auth_headers, sup_id=sup["id"], wh_id=wh["id"],
        sku_id=sku["id"], batch_id=bid,
    )
    assert created.status_code == 201, created.get_json()
    ret = created.get_json()["data"]
    rid = ret["id"]
    assert ret["status"] == "PENDING_APPROVAL"
    assert Decimal(str(ret["total_qty"])) == Decimal("10.0000")
    assert Decimal(str(ret["total_cost_amount"])) == Decimal("1000.00")

    # 未批准不能出库
    blocked = client.post(f"/api/v1/purchases/returns/{rid}/ship", headers=auth_headers, json={})
    assert blocked.status_code == 400, blocked.get_json()

    assert client.post(
        f"/api/v1/purchases/returns/{rid}/approve", headers=auth_headers
    ).status_code == 200

    shipped = client.post(
        f"/api/v1/purchases/returns/{rid}/ship",
        headers=auth_headers,
        json={"logistics_company": "德邦快递", "tracking_no": "PR-WL-0001"},
    )
    assert shipped.status_code == 200, shipped.get_json()
    assert shipped.get_json()["data"]["status"] == "SHIPPED"

    with app.app_context():
        batch = db.session.query(InventoryBatch).filter_by(id=bid).one()
        assert Decimal(batch.stock_qty) == Decimal("90.0000")
        log = (
            db.session.query(InventoryLog)
            .filter_by(ref_type="PURCHASE_RETURN", ref_id=rid)
            .one()
        )
        assert Decimal(log.change_qty) == Decimal("-10.0000")
        assert log.type == "OUT"

    recv = client.post(
        f"/api/v1/purchases/returns/{rid}/receive",
        headers=auth_headers,
        json={"receive_remark": "供应商已签收"},
    )
    assert recv.status_code == 200, recv.get_json()
    assert recv.get_json()["data"]["status"] == "RECEIVED"

    closed = client.post(f"/api/v1/purchases/returns/{rid}/close", headers=auth_headers)
    assert closed.status_code == 200
    assert closed.get_json()["data"]["status"] == "CLOSED"

    # 索赔：关联退货，分两次核销，超额拦截
    claim = client.post(
        "/api/v1/purchases/claims",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "purchase_return_id": rid,
            "claim_type": "DEDUCT",
            "amount": "1200.00",
            "reason": "货款抵扣：退货成本+检测费",
        },
    )
    assert claim.status_code == 201, claim.get_json()
    cid = claim.get_json()["data"]["id"]
    assert claim.get_json()["data"]["status"] == "OPEN"

    s1 = client.post(
        f"/api/v1/purchases/claims/{cid}/settle",
        headers=auth_headers,
        json={"amount": "600.00", "method": "PURCHASE_DEDUCT", "ref_no": "PO-DEDUCT-1"},
    )
    assert s1.status_code == 200, s1.get_json()
    assert s1.get_json()["data"]["status"] == "PARTIAL"
    assert len(s1.get_json()["data"]["settlements"]) == 1

    over = client.post(
        f"/api/v1/purchases/claims/{cid}/settle",
        headers=auth_headers,
        json={"amount": "700.00", "method": "PURCHASE_DEDUCT"},
    )
    assert over.status_code == 400, over.get_json()

    s2 = client.post(
        f"/api/v1/purchases/claims/{cid}/settle",
        headers=auth_headers,
        json={"amount": "600.00", "method": "CASH_RECEIVED", "ref_no": "BANK-88"},
    )
    assert s2.status_code == 200, s2.get_json()
    body = s2.get_json()["data"]
    assert body["status"] == "SETTLED"
    assert Decimal(str(body["settled_amount"])) == Decimal("1200.00")
    assert len(body["settlements"]) == 2


def test_claim_without_return_allowed_and_overstock_rejected(
    client, auth_headers, app
):
    wh, sup, sku = _setup_stock(client, auth_headers, qty="5.0000")
    bid = _batch_id(app)

    # 货不退、仅质量扣款：不关联退货单也可登记索赔
    claim = client.post(
        "/api/v1/purchases/claims",
        headers=auth_headers,
        json={
            "supplier_id": sup["id"],
            "claim_type": "DEDUCT",
            "amount": "300.00",
            "reason": "让步接收折价扣款",
        },
    )
    assert claim.status_code == 201, claim.get_json()
    assert claim.get_json()["data"]["purchase_return_id"] is None

    # 退货数量超过实物库存：创建即拦截，且不产生单据
    too_much = _create_return(
        client, auth_headers, sup_id=sup["id"], wh_id=wh["id"],
        sku_id=sku["id"], batch_id=bid, qty="99",
    )
    assert too_much.status_code == 400, too_much.get_json()


def _role_headers(client, app, role_code: str, username: str):
    with app.app_context():
        emp = Employee(name=f"{role_code}退供权限测试", status=1)
        db.session.add(emp)
        db.session.flush()
        role = db.session.query(Role).filter(Role.role_code == role_code).one()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            is_super_admin=0,
            data_scope=DataScope.COMPANY.value,
            status=1,
            token_version=1,
        )
        user.set_password("Password123!")
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        db.session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "Password123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    return {"Authorization": f"Bearer {resp.get_json()['data']['access_token']}"}


def test_purchaser_warehouse_cannot_approve_or_settle_but_finance_can(
    client, auth_headers, app
):
    purchaser = _role_headers(client, app, "purchaser", "purch_pr_20261223")
    warehouse = _role_headers(client, app, "warehouse", "wh_pr_20261223")
    finance = _role_headers(client, app, "finance", "fin_pr_20261223")

    # 采购可发起退货（越过权限层，空 body 停在参数校验而非 403）
    assert client.post("/api/v1/purchases/returns", headers=purchaser, json={}).status_code in (
        400, 422
    )
    # 仓管可出库登记（同样越过权限层）
    assert client.post(
        "/api/v1/purchases/returns/1/ship", headers=warehouse, json={}
    ).status_code in (400, 404)

    # 采购/仓管不能审批、不能核销索赔（权限层直接 403）
    assert client.post(
        "/api/v1/purchases/returns/999999/approve", headers=purchaser
    ).status_code == 403
    assert client.post(
        "/api/v1/purchases/returns/999999/approve", headers=warehouse
    ).status_code == 403
    assert client.post(
        "/api/v1/purchases/claims/999999/settle", headers=purchaser, json={}
    ).status_code == 403
    assert client.post(
        "/api/v1/purchases/claims/999999/settle", headers=warehouse, json={}
    ).status_code == 403

    # 财务有审批与核销权：越过权限层后停在“单据不存在”(404)，而非 403
    assert client.post(
        "/api/v1/purchases/returns/999999/approve", headers=finance
    ).status_code == 404
    assert client.post(
        "/api/v1/purchases/claims/999999/settle", headers=finance, json={}
    ).status_code in (400, 404, 422)


def test_return_rejects_purchase_item_from_another_supplier(client, auth_headers, app):
    wh, supplier_a, sku = _setup_stock(client, auth_headers)
    supplier_b = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-PR-2", "supplier_name": "另一家退供供应商"},
    ).get_json()["data"]
    inbound = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": supplier_b["id"],
            "batch_no": "B-PR-02",
            "qty": "5.0000",
            "purchase_price": "80.0000",
            "expire_date": "2027-12-31",
        },
    )
    assert inbound.status_code in (200, 201), inbound.get_json()
    batch_b_id = _batch_id(app, "B-PR-02")

    with app.app_context():
        po = PurchaseOrder(
            purchase_no="PO-PR-SUP-A",
            supplier_id=supplier_a["id"],
            warehouse_id=wh["id"],
            total_amount=Decimal("100.00"),
        )
        db.session.add(po)
        db.session.flush()
        purchase_item = PurchaseOrderItem(
            purchase_id=po.id,
            sku_id=sku["id"],
            quantity=Decimal("1.0000"),
            unit_price=Decimal("100.0000"),
            total_price=Decimal("100.00"),
        )
        db.session.add(purchase_item)
        db.session.commit()
        purchase_item_id = purchase_item.id

    response = client.post(
        "/api/v1/purchases/returns",
        headers=auth_headers,
        json={
            "supplier_id": supplier_b["id"],
            "warehouse_id": wh["id"],
            "items": [
                {
                    "sku_id": sku["id"],
                    "batch_id": batch_b_id,
                    "purchase_item_id": purchase_item_id,
                    "quantity": "1.0000",
                    "unit": "kg",
                }
            ],
        },
    )
    assert response.status_code == 400, response.get_json()
    assert "供应商不一致" in response.get_json()["message"]


def test_return_cannot_reject_or_cancel_while_active_claim_linked(client, auth_headers, app):
    wh, supplier, sku = _setup_stock(client, auth_headers)
    batch_id = _batch_id(app, "B-PR-01")

    ret = client.post(
        "/api/v1/purchases/returns",
        headers=auth_headers,
        json={
            "supplier_id": supplier["id"],
            "warehouse_id": wh["id"],
            "items": [
                {
                    "sku_id": sku["id"],
                    "batch_id": batch_id,
                    "quantity": "2.0000",
                    "unit": "kg",
                }
            ],
        },
    ).get_json()["data"]

    claim = client.post(
        "/api/v1/purchases/claims",
        headers=auth_headers,
        json={
            "supplier_id": supplier["id"],
            "purchase_return_id": ret["id"],
            "claim_type": "DEDUCT",
            "amount": "100.00",
            "reason": "退供质量扣款",
        },
    ).get_json()["data"]

    # Reject and cancel must both be blocked while the linked claim is active
    reject_resp = client.post(
        f"/api/v1/purchases/returns/{ret['id']}/reject",
        headers=auth_headers,
        json={"reason": "尝试驳回已关联索赔的退供单"},
    )
    assert reject_resp.status_code == 400, reject_resp.get_json()
    assert "已关联有效索赔单" in reject_resp.get_json()["message"]

    cancel_resp = client.post(
        f"/api/v1/purchases/returns/{ret['id']}/cancel",
        headers=auth_headers,
        json={"reason": "尝试取消已关联索赔的退供单"},
    )
    assert cancel_resp.status_code == 400, cancel_resp.get_json()
    assert "已关联有效索赔单" in cancel_resp.get_json()["message"]

    # Cancelling the unsettled claim unblocks cancelling/rejecting the return
    claim_cancel = client.post(
        f"/api/v1/purchases/claims/{claim['id']}/cancel",
        headers=auth_headers,
    )
    assert claim_cancel.status_code == 200, claim_cancel.get_json()

    reject_after = client.post(
        f"/api/v1/purchases/returns/{ret['id']}/reject",
        headers=auth_headers,
        json={"reason": "作废索赔后允许驳回"},
    )
    assert reject_after.status_code == 200, reject_after.get_json()
    assert reject_after.get_json()["data"]["status"] == "REJECTED"
