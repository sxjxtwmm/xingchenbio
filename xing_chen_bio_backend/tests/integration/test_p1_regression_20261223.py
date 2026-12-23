"""P1 销项回归（2026-12-23）。

- P1-2 权限实时失效：角色权限被回收后，旧 token 下一次请求即 403，
  无需 bump token_version（每请求实时查库构建 claims）。
- P2-7 收款幂等重放：同一显式幂等键重复提交只产生一条收款流水，
  返回首次结果，订单收款不翻倍。
"""

from __future__ import annotations

from decimal import Decimal

from app.core.constants import OrderPayStatus, PaymentRecordStatus
from app.extensions import db
from app.models.finance import OrderPayment
from app.models.auth import RolePermission, UserAccount


def _customer_order(client, auth_headers, *, paid: bool, amount: str = "200.0000"):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "P1回归主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "P1回归店", "platform": "OFFLINE"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "P1客户", "phone": "13800004444"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "P1原料", "cas_no": "0000-00-3"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "package_size": "1kg/袋",
            "sku_code": "P1-KG-01",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": shop["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": paid,
            "items": [
                {"sku_id": sku["id"], "quantity": "1", "unit": "kg", "unit_price": amount}
            ],
        },
    )
    assert order.status_code in (200, 201), order.get_json()
    return order.get_json()["data"]


def test_permission_revocation_takes_effect_without_token_bump(app, client, auth_headers):
    # 找到 supplier:read 权限 id
    perms = client.get("/api/v1/auth/permissions", headers=auth_headers).get_json()["data"]
    supplier_read_id = next(p["id"] for p in perms if p["perm_code"] == "supplier:read")

    role = client.post(
        "/api/v1/auth/roles",
        headers=auth_headers,
        json={"role_code": "p1_tmp_role", "role_name": "P1临时角色", "data_scope": "COMPANY"},
    ).get_json()["data"]
    assign = client.post(
        f"/api/v1/auth/roles/{role['id']}/permissions",
        headers=auth_headers,
        json={"ids": [supplier_read_id]},
    )
    assert assign.status_code in (200, 201), assign.get_json()

    user = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "p1_user",
            "password": "P1Password1",
            "data_scope": "COMPANY",
            "role_ids": [role["id"]],
        },
    )
    assert user.status_code in (200, 201), user.get_json()

    token = client.post(
        "/api/v1/auth/login",
        json={"username": "p1_user", "password": "P1Password1"},
    ).get_json()["data"]["access_token"]
    user_headers = {"Authorization": f"Bearer {token}"}

    # 授权期间可访问供应商列表
    ok = client.get("/api/v1/partners/suppliers", headers=user_headers)
    assert ok.status_code == 200, ok.get_json()

    with app.app_context():
        before_version = db.session.query(UserAccount.token_version).filter_by(
            username="p1_user"
        ).scalar()

    # 模拟迁移回收/直接删权限行（如 0004 回收销售发货权）：不经过会 bump
    # token_version 的角色编辑接口，直接删除角色-权限关联并提交。
    with app.app_context():
        deleted = (
            db.session.query(RolePermission)
            .filter(RolePermission.role_id == role["id"])
            .delete(synchronize_session=False)
        )
        db.session.commit()
        assert deleted >= 1

    with app.app_context():
        after_version = db.session.query(UserAccount.token_version).filter_by(
            username="p1_user"
        ).scalar()
    # 删权限行不 bump token_version
    assert after_version == before_version

    # 旧 token 下一次请求即由每请求实时查库构建的 claims 判定为无权限 -> 403（而非 401）
    denied = client.get("/api/v1/partners/suppliers", headers=user_headers)
    assert denied.status_code == 403


def test_payment_explicit_idempotency_replay_single_row(app, client, auth_headers):
    order = _customer_order(client, auth_headers, paid=False)
    key = "srv-p1-payment-replay-0001"
    body = {
        "order_id": order["id"],
        "pay_amount": "200.00",
        "pay_method": "bank_transfer",
        "idempotency_key": key,
        "remark": "幂等重放测试",
    }

    first = client.post("/api/v1/orders/payments", headers=auth_headers, json=body)
    assert first.status_code in (200, 201), first.get_json()
    first_pay = first.get_json()["data"]

    second = client.post("/api/v1/orders/payments", headers=auth_headers, json=body)
    assert second.status_code in (200, 201), second.get_json()
    second_pay = second.get_json()["data"]

    # 重放返回首次同一笔收款
    assert str(second_pay.get("pay_no")) == str(first_pay.get("pay_no"))
    assert second_pay.get("id") == first_pay.get("id")

    # 数据库仅一条 SUCCESS 收款，金额不翻倍
    with app.app_context():
        rows = (
            db.session.query(OrderPayment)
            .filter(
                OrderPayment.order_id == order["id"],
                OrderPayment.status == PaymentRecordStatus.SUCCESS.value,
            )
            .all()
        )
        assert len(rows) == 1
        assert Decimal(rows[0].pay_amount) == Decimal("200.00")

    # 订单已结清
    detail = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert detail["pay_status"] in ("PAID", OrderPayStatus.PAID.value)
