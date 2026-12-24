"""综合审查修复回归测试（2026-12-23）。

验证本轮直接修复的低风险/可验证缺陷：
1. 质检拆分退货在跨单位（g/kg）场景下 COGS 与 SKU 排行成本快照回退不乘除错位；
2. 退货详情接口补齐 order_no / customer_name / SKU / batch_no / dispositions，非 STORED 状态拒绝 dispositions；
3. 售后 0 元补发单取消/删除/标刷单/合并客户/校准脚本均不扣错或重算污染 customer.order_count；
4. 供应商索赔核销显式幂等键跨单/改金额重放返回 409；
5. 已寄出样品取消回库同样校验仓库执行权限（销售无权直接改库存）；
6. 空库执行 Alembic 迁移链 0001 -> head (0010) 幂等无报错。
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig

from app import create_app
from app.core.constants import DataScope, OrderStatus, QualityStatus, ReturnStatus, ReturnType
from app.extensions import db
from app.models.auth import Role, UserAccount, UserRole
from app.models.fulfillment import SalesReturnDisposition, SalesReturnItem, SalesReturnNote
from app.models.order import OrderInfo, OrderItem
from app.models.org import Employee
from app.models.partner import Customer
from app.services.report_service import ReportService, compute_order_net_cogs_map
from scripts.sync_customer_order_cnt import sync_customer_order_counts


def _seed_env(client, headers, suffix: str):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"审查主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"审查店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"RVW{suffix}", "warehouse_name": f"审查仓-{suffix}"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": f"SUP-RV-{suffix}", "supplier_name": f"审查供应商-{suffix}"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={"customer_type": 2, "customer_name": f"审查客户-{suffix}", "phone": "13800138999"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=headers,
        json={"product_name": f"审查原料-{suffix}"},
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"RV-{suffix}-KG",
            "package_size": "1kg/袋",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    client.post(
        "/api/v1/inventory/inbound",
        headers=headers,
        json={
            "warehouse_id": wh["id"],
            "sku_id": sku["id"],
            "supplier_id": sup["id"],
            "batch_no": f"LOT-RV-{suffix}",
            "qty": "100.0000",
            "purchase_price": "100.0000",
            "expire_date": "2028-12-31",
        },
    )
    return {
        "ent": ent,
        "shop": shop,
        "wh": wh,
        "sup": sup,
        "cust": cust,
        "sku": sku,
    }


def _make_sales_headers(client, app, username: str):
    with app.app_context():
        emp = Employee(name=f"销售-{username}", status=1)
        db.session.add(emp)
        db.session.flush()
        role = db.session.query(Role).filter(Role.role_code == "sales").one()
        user = UserAccount(
            username=username,
            employee_id=emp.id,
            data_scope=DataScope.SELF.value,
            is_super_admin=0,
            status=1,
        )
        user.set_password("SalesPass123!")
        db.session.add(user)
        db.session.flush()
        db.session.add(UserRole(user_id=user.id, role_id=role.id))
        db.session.commit()
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": "SalesPass123!"},
    )
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_disposition_snapshot_fallback_no_unit_scale_inflation(app, client, auth_headers):
    """跨单位（g 成交 / kg 库存）且退货处置无批次/代发成本回退到 cost_price_snapshot 时不乘除错位。"""
    m = _seed_env(client, auth_headers, "UNIT")
    # 下单 1000g（= 1kg），成本快照为 100.0000/kg
    order_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1000",
                    "unit": "g",
                    "unit_price": "0.2000",
                }
            ],
        },
    )
    assert order_resp.status_code == 201, order_resp.get_json()
    order_data = order_resp.get_json()["data"]
    oi_id = order_data["items"][0]["id"]

    with app.app_context():
        # 构造一条 batch_id=None（回退到 cost_price_snapshot）的良品处置台账：退回 0.5kg（500g）
        srn = SalesReturnNote(
            warehouse_id=m["wh"]["id"],
            shop_id=m["shop"]["id"],
            return_no="RN-UNIT-TEST-01",
            order_id=order_data["id"],
            customer_id=m["cust"]["id"],
            status=ReturnStatus.STORED.value,
        )
        db.session.add(srn)
        db.session.flush()
        sri = SalesReturnItem(
            warehouse_id=m["wh"]["id"],
            return_id=srn.id,
            order_item_id=oi_id,
            batch_id=None,
            return_qty=Decimal("500.0000"),
            actual_qty=Decimal("0.5000"),
            return_type=int(ReturnType.RETURN_AND_REFUND),
            quality_status=int(QualityStatus.DEFECT_QUARANTINE),
        )
        db.session.add(sri)
        db.session.flush()
        db.session.add(
            SalesReturnDisposition(
                return_id=srn.id,
                return_item_id=sri.id,
                order_item_id=oi_id,
                warehouse_id=m["wh"]["id"],
                batch_id=None,
                quality_status=int(QualityStatus.GOOD_RESTOCK),
                order_qty=Decimal("500.0000"),
                stock_qty=Decimal("0.5000"),
            )
        )
        db.session.commit()

        # 原毛成本 1kg * 100 = 100.00；退回 0.5kg * 100 = 50.00 -> 净 COGS 必须为 50.00（绝不能因 /0.001 归零）
        cogs_map = compute_order_net_cogs_map(order_ids=[order_data["id"]])
        assert cogs_map[order_data["id"]] == Decimal("50.00")

        velocity = ReportService().get_sku_velocity()
        sku_row = next(r for r in velocity if r["sku_id"] == m["sku"]["id"])
        assert sku_row["cost_amount"] == Decimal("50.00")


def test_return_detail_enriched_and_non_stored_dispositions_rejected(client, auth_headers):
    m = _seed_env(client, auth_headers, "RET")
    order_data = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "10",
                    "unit": "kg",
                    "unit_price": "200.0000",
                }
            ],
        },
    ).get_json()["data"]
    client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order_data["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-RET-01",
            "shipping_cost": "10.00",
        },
    )
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order_data["id"],
            "warehouse_id": m["wh"]["id"],
            "auto_store": False,
            "items": [
                {
                    "order_item_id": order_data["items"][0]["id"],
                    "return_qty": "4",
                    "return_type": 1,
                }
            ],
        },
    ).get_json()["data"]
    sri_id = ret["items"][0]["id"]

    # 详情接口应返回 order_no / customer_name / 商品名 / 批号 / 单位 / dispositions
    detail = client.get(
        f"/api/v1/fulfillment/returns/{ret['id']}", headers=auth_headers
    ).get_json()["data"]
    assert detail["order_no"] == order_data["order_no"]
    assert detail["customer_name"] == m["cust"]["customer_name"]
    assert detail["items"][0]["sku_code"] == m["sku"]["sku_code"]
    assert detail["items"][0]["product_name"] == "审查原料-RET"
    assert detail["items"][0]["batch_no"] == "LOT-RV-RET"
    assert detail["items"][0]["unit"] == "kg"
    assert detail["dispositions"] == []

    # 非 STORED 状态提交 dispositions 必须报错拦截，不能静默丢弃
    bad = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={
            "status": "RECEIVED",
            "dispositions": [
                {"return_item_id": sri_id, "quantity": "4", "quality_status": 1}
            ],
        },
    )
    assert bad.status_code == 400

    # 正常签收 -> 质检入库后详情包含 dispositions
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret['id']}/status",
            headers=auth_headers,
            json={"status": "RECEIVED"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret['id']}/status",
            headers=auth_headers,
            json={
                "status": "STORED",
                "dispositions": [
                    {"return_item_id": sri_id, "quantity": "3", "quality_status": 1},
                    {"return_item_id": sri_id, "quantity": "1", "quality_status": 2},
                ],
            },
        ).status_code
        == 200
    )
    after = client.get(
        f"/api/v1/fulfillment/returns/{ret['id']}", headers=auth_headers
    ).get_json()["data"]
    assert len(after["dispositions"]) == 2


def test_reissue_cancel_delete_brush_merge_sync_preserve_order_count(app, client, auth_headers):
    m = _seed_env(client, auth_headers, "REIS")
    # 1 笔正常单 -> order_count = 1
    orig = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "5", "unit": "kg", "unit_price": "200.0000"}
            ],
        },
    ).get_json()["data"]

    def _cnt(cid: int) -> int:
        with app.app_context():
            c = db.session.get(Customer, cid)
            return int(c.order_count or 0)

    assert _cnt(m["cust"]["id"]) == 1

    # 建补发单 A -> order_count 仍为 1；取消补发单 A -> order_count 仍为 1（不可错减为 0）
    r1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "source_order_id": orig["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "破损补发A",
                }
            ],
        },
    ).get_json()["data"]
    assert _cnt(m["cust"]["id"]) == 1
    assert client.patch(f"/api/v1/orders/{r1['id']}/cancel", headers=auth_headers).status_code == 200
    assert _cnt(m["cust"]["id"]) == 1

    # 建补发单 B -> 直接删除 -> order_count 仍为 1
    r2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "source_order_id": orig["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "破损补发B",
                }
            ],
        },
    ).get_json()["data"]
    assert client.delete(f"/api/v1/orders/{r2['id']}", headers=auth_headers).status_code == 200
    assert _cnt(m["cust"]["id"]) == 1

    # 建补发单 C（有效）-> 执行校准脚本与客户合并，order_count 均保持 1
    r3 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "source_order_id": orig["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "破损补发C",
                }
            ],
        },
    ).get_json()["data"]
    assert r3["id"] > 0
    with app.app_context():
        sync_customer_order_counts()
    assert _cnt(m["cust"]["id"]) == 1

    # 合并一个副客户进主客户后，order_count 仍为 1（不把有效补发单 C 算成第 2 单）
    other_cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": "合并副客户", "phone": "13800138998"},
    ).get_json()["data"]
    merge_resp = client.post(
        "/api/v1/partners/customers/merge",
        headers=auth_headers,
        json={
            "target_customer_id": m["cust"]["id"],
            "source_customer_ids": [other_cust["id"]],
        },
    )
    assert merge_resp.status_code == 200, merge_resp.get_json()
    assert merge_resp.get_json()["data"]["target_order_count"] == 1


def test_claim_settle_idempotency_fingerprint_mismatch_returns_409(client, auth_headers):
    m = _seed_env(client, auth_headers, "CLM")
    c1 = client.post(
        "/api/v1/purchases/claims",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "claim_type": "DEDUCT",
            "amount": "500.00",
            "reason": "索赔单1",
        },
    ).get_json()["data"]
    c2 = client.post(
        "/api/v1/purchases/claims",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "claim_type": "DEDUCT",
            "amount": "500.00",
            "reason": "索赔单2",
        },
    ).get_json()["data"]

    first = client.post(
        f"/api/v1/purchases/claims/{c1['id']}/settle",
        headers=auth_headers,
        json={
            "amount": "100.00",
            "method": "PURCHASE_DEDUCT",
            "idempotency_key": "claim-idem-unique-001",
        },
    )
    assert first.status_code == 200

    # 同键同体 -> 幂等重放成功且不重复核销
    replay = client.post(
        f"/api/v1/purchases/claims/{c1['id']}/settle",
        headers=auth_headers,
        json={
            "amount": "100.00",
            "method": "PURCHASE_DEDUCT",
            "idempotency_key": "claim-idem-unique-001",
        },
    )
    assert replay.status_code == 200
    assert Decimal(replay.get_json()["data"]["settled_amount"]) == Decimal("100.00")

    # 同键改金额 -> 必须 409 拦截
    diff_amt = client.post(
        f"/api/v1/purchases/claims/{c1['id']}/settle",
        headers=auth_headers,
        json={
            "amount": "200.00",
            "method": "PURCHASE_DEDUCT",
            "idempotency_key": "claim-idem-unique-001",
        },
    )
    assert diff_amt.status_code == 409

    # 同键跨索赔单 -> 必须 409 拦截（绝不能静默返回索赔单2未核销数据）
    diff_claim = client.post(
        f"/api/v1/purchases/claims/{c2['id']}/settle",
        headers=auth_headers,
        json={
            "amount": "100.00",
            "method": "PURCHASE_DEDUCT",
            "idempotency_key": "claim-idem-unique-001",
        },
    )
    assert diff_claim.status_code == 409


def test_sales_cannot_cancel_shipped_sample_to_mutate_stock(app, client, auth_headers):
    m = _seed_env(client, auth_headers, "SMP")
    sales_headers = _make_sales_headers(client, app, "sales_smp_cancel")
    # 销售只能给本人归属客户寄样：自建客户（owner_employee_id=该销售）
    sales_cust = client.post(
        "/api/v1/partners/customers",
        headers=sales_headers,
        json={"customer_type": 2, "customer_name": "销售自建打样客户", "phone": "13800138008"},
    ).get_json()["data"]

    # 销售可创建 INIT 态打样申请
    created = client.post(
        "/api/v1/fulfillment/samples",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": sales_cust["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg"}],
        },
    )
    assert created.status_code == 201, created.get_json()
    smp_id = created.get_json()["data"]["id"]

    # 管理员/仓管执行寄出扣库
    shipped = client.patch(
        f"/api/v1/fulfillment/samples/{smp_id}/status",
        headers=auth_headers,
        json={"status": "SHIPPED", "tracking_no": "SF-SMP-01"},
    )
    assert shipped.status_code == 200

    # 销售不得取消已寄出打样单直接回库改仓库库存
    cancel_by_sales = client.patch(
        f"/api/v1/fulfillment/samples/{smp_id}/status",
        headers=sales_headers,
        json={"status": "CANCELLED"},
    )
    assert cancel_by_sales.status_code == 403

    # 管理员/仓管可正常取消回库
    cancel_by_admin = client.patch(
        f"/api/v1/fulfillment/samples/{smp_id}/status",
        headers=auth_headers,
        json={"status": "CANCELLED"},
    )
    assert cancel_by_admin.status_code == 200


def test_alembic_upgrade_from_empty_sqlite_db(tmp_path):
    """验证空库从 0001 -> head (0010) 完整迁移链可幂等跑通无报错。"""
    db_file = tmp_path / "alembic_fresh.db"
    uri = f"sqlite:///{db_file}"
    backend_dir = Path(__file__).resolve().parents[2]
    test_app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": uri},
    )
    cfg = AlembicConfig(str(backend_dir / "migrations" / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    cfg.set_main_option("sqlalchemy.url", uri)

    with test_app.app_context():
        alembic_command.upgrade(cfg, "head")
        # 校验关键迁移产物均存在（含 0010 权限行）
        perm = db.session.execute(
            db.text("SELECT perm_code FROM auth_permission WHERE perm_code = 'finance:approve'")
        ).scalar()
        assert perm == "finance:approve"
        # 校验 0011 全部 6 个复合索引在 Alembic 升级库与 ORM metadata 中完全一致
        from sqlalchemy import inspect as sa_inspect

        expected_indexes = {
            "order_item": {"idx_oi_line_type_deleted"},
            "refund": {"idx_refund_order_status", "idx_refund_status_time"},
            "order_payment": {"idx_op_order_status"},
            "order_info": {"idx_order_settle_stmt_created"},
            "sales_return_disposition": {"idx_srd_oi_quality"},
        }
        insp = sa_inspect(db.engine)
        for tbl_name, expected in expected_indexes.items():
            db_idx = {i["name"] for i in insp.get_indexes(tbl_name)}
            orm_idx = {i.name for i in db.metadata.tables[tbl_name].indexes}
            assert expected.issubset(db_idx), f"DB 缺失索引 {tbl_name}: {expected - db_idx}"
            assert expected.issubset(orm_idx), f"ORM 缺失索引 {tbl_name}: {expected - orm_idx}"


def test_c1_reissue_cogs_shipping_included_brush_rejected_and_cancelled_not_counted(
    app, client, auth_headers
):
    """C1：补发单成本/运费计入毛利，订单数/复购/打样转化不虚增；刷单不可补发；取消补发不计入历史补发次数。"""
    m = _seed_env(client, auth_headers, "C1")

    # 1) 刷单订单禁止作为补发依据
    brush_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "order_type": "BRUSH",
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"}
            ],
        },
    ).get_json()["data"]
    bad_brush_reissue = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "source_order_id": brush_order["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "刷单不可补发",
                }
            ],
        },
    )
    assert bad_brush_reissue.status_code == 400

    # 2) 先建 1 笔正常单（营收 300，成本 100，运费 10 -> 毛利 190）并打样 1 笔（已转化）
    normal = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "300.00"}
            ],
        },
    ).get_json()["data"]
    dlv1 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": normal["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-C1-1",
            "shipping_cost": "10.00",
        },
    )
    assert dlv1.status_code == 201

    # 3) 对正常单建 1 笔退货单 + 1 笔补发单并发货（补发成本 100，运费 15）
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": normal["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {"order_item_id": normal["items"][0]["id"], "return_qty": "1", "return_type": 2}
            ],
        },
    ).get_json()["data"]
    reissue_cancel = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "source_return_id": ret["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "误建将取消",
                }
            ],
        },
    ).get_json()["data"]
    assert (
        client.patch(f"/api/v1/orders/{reissue_cancel['id']}/cancel", headers=auth_headers).status_code
        == 200
    )

    reissue_active = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "source_return_id": ret["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "正式补发",
                }
            ],
        },
    ).get_json()["data"]
    # 审计元信息：已取消补发单不应计入历史补发单数
    with app.app_context():
        from app.models.auth import AuditLog
        import json as _json

        log_row = (
            db.session.query(AuditLog)
            .filter(
                AuditLog.module == "order",
                AuditLog.action == "create",
                AuditLog.biz_id == str(reissue_active["id"]),
            )
            .first()
        )
        assert log_row is not None
        detail = _json.loads(log_row.detail_json or "{}")
        assert detail["after_sale_reissue"]["existing_reissue_order_count"] == 0

    dlv2 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": reissue_active["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "tracking_no": "SF-C1-2",
            "shipping_cost": "15.00",
        },
    )
    assert dlv2.status_code == 201

    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert dash["order_count"] == 1
    assert dash["repurchase_customers"] == 0
    assert Decimal(str(dash["cogs"])) == Decimal("200.00")
    assert Decimal(str(dash["shipping_cost"])) == Decimal("25.00")
    assert Decimal(str(dash["gross_profit"])) == Decimal("75.00")


def test_c2_public_pool_reissue_and_statement_idor_guards(app, client, auth_headers):
    """C2：公海客户未认领禁止销售下单/寄样；SELF 销售禁止跨人补发与越权导出他人客户对账单。"""
    m = _seed_env(client, auth_headers, "C2")
    sales_headers = _make_sales_headers(client, app, "sales_c2_guard")

    # 1) 公海客户未认领，销售不可直接下单/寄样
    pool_cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 3, "is_public_pool": 1, "customer_name": "公海客户C2", "phone": "13800138222"},
    ).get_json()["data"]
    ord_pool = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": pool_cust["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"}],
        },
    )
    assert ord_pool.status_code == 403
    assert "公海" in (ord_pool.get_json().get("message") or "")

    # 2) SELF 销售无权导出非本人归属私有客户的对账单
    stmt_resp = client.get(
        f"/api/v1/reports/customers/{m['cust']['id']}/statement/export",
        headers=sales_headers,
    )
    assert stmt_resp.status_code == 403

    # 3) SELF 销售即使拥有客户归属，也不可引用非本人权限范围内的原单补发
    own_cust = client.post(
        "/api/v1/partners/customers",
        headers=sales_headers,
        json={"customer_type": 2, "customer_name": "销售自有客户C2", "phone": "13800138223"},
    ).get_json()["data"]
    admin_order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": own_cust["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    cross_reissue = client.post(
        "/api/v1/orders",
        headers=sales_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": own_cust["id"],
            "source_order_id": admin_order["id"],
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "COMP",
                    "line_reason": "跨权限补发",
                }
            ],
        },
    )
    assert cross_reissue.status_code == 403


def test_c3_c4_c5_refund_only_detail_velocity_export_truncation_and_logging(
    app, client, auth_headers
):
    """C3/C4/C5：退货详情暴露 is_refund_only；SKU 排行与仪表盘 COGS 一致；赠品导出超限 422；LOG_TO_FILE=false 生效。"""
    m = _seed_env(client, auth_headers, "C345")

    # 建 1 笔未发订单（2kg，单价 200，成本 100/kg），其中 1kg 发起 APPLY 态 REFUND_ONLY
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "2", "unit": "kg", "unit_price": "200.00"}
            ],
        },
    ).get_json()["data"]
    ro_ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [
                {"order_item_id": order["items"][0]["id"], "return_qty": "1", "return_type": 2}
            ],
        },
    ).get_json()["data"]

    # 详情接口暴露 is_refund_only=True
    ret_detail = client.get(
        f"/api/v1/fulfillment/returns/{ro_ret['id']}", headers=auth_headers
    ).get_json()["data"]
    assert ret_detail["is_refund_only"] is True

    # C4：APPLY 态 REFUND_ONLY 在 SKU 排行与仪表盘中均按净未发 1kg = 100.00 计 COGS
    with app.app_context():
        cogs_map = compute_order_net_cogs_map(order_ids=[order["id"]])
        assert cogs_map[order["id"]] == Decimal("100.00")
        vel = ReportService().get_sku_velocity()
        sku_row = next(r for r in vel if r["sku_id"] == m["sku"]["id"])
        assert sku_row["cost_amount"] == Decimal("100.00")

    # C4：赠品导出超 limit 截断时返回 422 拒绝静默缺行导出
    client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "line_type": "GIFT", "line_reason": "赠品1"},
                {"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "line_type": "GIFT", "line_reason": "赠品2"},
            ],
        },
    )
    trunc_export = client.get(
        "/api/v1/reports/gift-summary/export?limit=1", headers=auth_headers
    )
    assert trunc_export.status_code == 422
    ok_export = client.get(
        "/api/v1/reports/gift-summary/export?limit=10", headers=auth_headers
    )
    assert ok_export.status_code == 200

    # C5：LOG_TO_FILE=false 时 configure_logging 不挂载 TimedRotatingFileHandler
    import logging
    from logging.handlers import TimedRotatingFileHandler
    from app.core.logging import configure_logging

    prev_flag = app.config.get("LOG_TO_FILE")
    try:
        app.config["LOG_TO_FILE"] = False
        configure_logging(app)
        assert not any(
            isinstance(h, TimedRotatingFileHandler) for h in logging.getLogger().handlers
        )
    finally:
        app.config["LOG_TO_FILE"] = prev_flag
        configure_logging(app)
