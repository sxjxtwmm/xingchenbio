"""Regression tests for bio-raw-material ERP inventory, state machine, unit conversion, and finance."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.core.constants import QualityStatus
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.services.inventory_service import InventoryService


def _seed_master_data(client, auth_headers):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={"entity_name": "审计回归主体"},
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": "审计回归店铺", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": "WH-AUD", "warehouse_name": "审计主仓"},
    ).get_json()["data"]
    sup1 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-AUD-1", "supplier_name": "审计供应商甲"},
    ).get_json()["data"]
    sup2 = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": "SUP-AUD-2", "supplier_name": "审计供应商乙"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "辅酶Q10原料"},
    ).get_json()["data"]
    sku_kg = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": "Q10-1KG",
            "package_size": "1kg/桶",
            "base_unit": "kg",
        },
    ).get_json()["data"]
    sku_g = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": "Q10-500G",
            "package_size": "500g/袋",
            "base_unit": "g",
        },
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "审计月结制药厂",
            "credit_code": "91140100MA0K12345X",
            "contact_person": "张采购",
            "phone": "13800138000",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "50000.00",
        },
    ).get_json()["data"]
    return {
        "shop": shop,
        "wh": wh,
        "sup1": sup1,
        "sup2": sup2,
        "spu": spu,
        "sku_kg": sku_kg,
        "sku_g": sku_g,
        "cust": cust,
    }


def test_substituted_sku_and_unit_conversion_return_and_refund_cap(client, auth_headers):
    """P0-1 & P1-3: 订单按 kg 下单，仓库换规按 g 发货，退货与退款上限及批次实物回库双向精确换算。"""
    m = _seed_master_data(client, auth_headers)
    exp = (date.today() + timedelta(days=180)).isoformat()

    # 入库基础单位为 g 的 SKU 2000g
    batch_g = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_g"]["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-Q10-G01",
            "qty": "2000",
            "purchase_price": "0.3000",
            "expire_date": exp,
        },
    ).get_json()["data"]

    # 客户下单 1 kg（单价 1000 元/kg，实收 1000 元）
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "settlement_type": "PREPAID",
            "items": [
                {
                    "sku_id": m["sku_kg"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "unit_price": "1000.00",
                }
            ],
        },
    ).get_json()["data"]
    order_item_id = order["items"][0]["id"]

    # 仓库换规格发货：发 1000 克 的 sku_g（中文单位自动换算，抵扣 1 kg）
    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "15.00",
            "items": [
                {
                    "order_item_id": order_item_id,
                    "sku_id": m["sku_g"]["id"],
                    "quantity": "1000",
                    "unit": "克",
                }
            ],
        },
    )
    assert ship_resp.status_code == 201
    assert ship_resp.get_json()["data"]["order_status"] == "DELIVERED"

    # 校验批次扣减了 1000g，剩余 1000g
    b_after_ship = db.session.get(InventoryBatch, batch_g["id"])
    assert Decimal(b_after_ship.available_qty) == Decimal("1000.0000")

    # 客户退货 0.4 kg -> 订单单位计退 0.4，实物回库到 sku_g 批次应为 +400g（可用变 1400g）
    ret_resp = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {
                    "order_item_id": order_item_id,
                    "return_qty": "0.4",
                    "return_type": 1,
                    "quality_status": 1,
                }
            ],
        },
    )
    assert ret_resp.status_code == 201
    ret_data = ret_resp.get_json()["data"]
    assert ret_data["status"] == "APPLY"
    assert Decimal(str(ret_data["items"][0]["return_qty"])) == Decimal("0.4")
    # 未质检入库前不提前回补可售库存
    assert Decimal(str(ret_data["items"][0]["actual_qty"])) == Decimal("0")
    db.session.expire_all()
    assert Decimal(db.session.get(InventoryBatch, batch_g["id"]).available_qty) == Decimal("1000.0000")

    # 仓库确认签收 -> 质检入库后回补 +400g（可用变 1400g）
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret_data['id']}/status",
            headers=auth_headers,
            json={"status": "RECEIVED"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/fulfillment/returns/{ret_data['id']}/status",
            headers=auth_headers,
            json={"status": "STORED"},
        ).status_code
        == 200
    )
    ret_after_store = client.get(
        f"/api/v1/fulfillment/returns/{ret_data['id']}", headers=auth_headers
    ).get_json()["data"]
    assert Decimal(str(ret_after_store["items"][0]["actual_qty"])) == Decimal("400")

    db.session.expire_all()
    b_after_ret = db.session.get(InventoryBatch, batch_g["id"])
    assert Decimal(b_after_ret.available_qty) == Decimal("1400.0000")

    # 财务按退货单退款：上限应为 0.4 * 1000 = 400.00 元，退 401 元必须被拦截
    over_ref = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "return_id": ret_data["id"],
            "refund_amount": "401.00",
        },
    )
    assert over_ref.status_code == 400

    ok_ref = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "return_id": ret_data["id"],
            "refund_amount": "400.00",
        },
    )
    assert ok_ref.status_code == 201


def test_batch_merge_traceability_and_expired_return_quarantine(client, auth_headers):
    """P0-2 & P0-3: 同批号混供应商/混效期拦截；过期批次退货自动转入锁定隔离池而非可售库存。"""
    m = _seed_master_data(client, auth_headers)
    exp1 = (date.today() + timedelta(days=90)).isoformat()
    exp2 = (date.today() + timedelta(days=120)).isoformat()

    b1 = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_kg"]["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-MERGE-01",
            "qty": "10",
            "purchase_price": "200.00",
            "expire_date": exp1,
        },
    )
    assert b1.status_code == 201
    batch_id = b1.get_json()["data"]["id"]

    # 不同供应商使用同一批号并批 -> 400 拦截
    conflict_sup = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_kg"]["id"],
            "supplier_id": m["sup2"]["id"],
            "batch_no": "LOT-MERGE-01",
            "qty": "5",
            "purchase_price": "200.00",
            "expire_date": exp1,
        },
    )
    assert conflict_sup.status_code == 400

    # 同一供应商但保质期不一致并批 -> 400 拦截
    conflict_exp = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_kg"]["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-MERGE-01",
            "qty": "5",
            "purchase_price": "200.00",
            "expire_date": exp2,
        },
    )
    assert conflict_exp.status_code == 400

    # 模拟该批次已过期后发生良品退货回库 -> 自动进入 -EXPIRED 锁定批次，不可进入可售库存
    batch_obj = db.session.get(InventoryBatch, batch_id)
    batch_obj.expire_date = date.today() - timedelta(days=1)
    db.session.commit()

    target = InventoryService().restock_from_return(
        company_id=batch_obj.company_id,
        batch_id=batch_id,
        qty=Decimal("2.0000"),
        quality_status=QualityStatus.GOOD_RESTOCK,
        return_id=999,
        inbound_no="TH-TEST-EXP",
        commit=True,
    )
    assert target.batch_no.endswith("-EXPIRED")
    assert Decimal(target.available_qty) == Decimal("0.0000")
    assert Decimal(target.locked_qty) == Decimal("2.0000")


def test_finished_order_blocks_reship_and_cross_dimension_unit_blocked(client, auth_headers):
    """P0-4 & P1-3: 已完结订单禁止继续发货/编辑；重量与体积跨量纲换算严格拦截。"""
    m = _seed_master_data(client, auth_headers)
    exp = (date.today() + timedelta(days=180)).isoformat()
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_kg"]["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-FIN-01",
            "qty": "20",
            "purchase_price": "100.00",
            "expire_date": exp,
        },
    )

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "settlement_type": "PREPAID",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "10", "unit": "kg", "unit_price": "200.00"}],
        },
    ).get_json()["data"]
    oi_id = order["items"][0]["id"]

    # 跨量纲（ml 发 kg SKU）-> 400 拦截
    bad_unit_ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": oi_id, "quantity": "500", "unit": "ml"}],
        },
    )
    assert bad_unit_ship.status_code == 400

    # 部分发货 4kg 后手动完结订单
    part_ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": oi_id, "quantity": "4", "unit": "kg"}],
        },
    )
    assert part_ship.status_code == 201
    fin_resp = client.patch(f"/api/v1/orders/{order['id']}/finish", headers=auth_headers)
    assert fin_resp.status_code == 200
    assert fin_resp.get_json()["data"]["order_status"] == "FINISHED"

    # 完结后禁止再次发货（防止状态从 FINISHED 倒退回 DELIVERED 并误扣库存）
    reship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "10.00",
            "items": [{"order_item_id": oi_id, "quantity": "6", "unit": "kg"}],
        },
    )
    assert reship.status_code == 400


def test_monthly_statement_syncs_on_payment_refund_and_locks_confirmed_cancel(client, auth_headers):
    """P0-4 & P2-1: 月结出账后登记收/退款自动同步重算账单余额；已确认账单禁止取消订单；在途采购单保护供应商/仓库/SKU不被删。"""
    m = _seed_master_data(client, auth_headers)

    # 创建在途采购单 -> 供应商、仓库、SKU、SPU 均禁止删除
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup1"]["id"],
            "warehouse_id": m["wh"]["id"],
            "shipping_fee": "20.00",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "5", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert po["id"] > 0
    assert client.delete(f"/api/v1/partners/suppliers/{m['sup1']['id']}", headers=auth_headers).status_code == 400
    assert client.delete(f"/api/v1/org/warehouses/{m['wh']['id']}", headers=auth_headers).status_code == 400
    assert client.delete(f"/api/v1/products/skus/{m['sku_kg']['id']}", headers=auth_headers).status_code == 400
    assert client.delete(f"/api/v1/products/spus/{m['spu']['id']}", headers=auth_headers).status_code == 400

    # 创建月结订单并生成当月对账单
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "2", "unit": "kg", "unit_price": "500.00"}],
        },
    ).get_json()["data"]
    period = order["created_at"][:7]

    gen = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": period, "customer_id": m["cust"]["id"]},
    )
    assert gen.status_code == 201
    st = gen.get_json()["data"]["statements"][0]
    assert Decimal(st["unpaid_amount"]) == Decimal("1000.00")

    # 确认对账单后，禁止直接取消或删除该订单
    conf = client.patch(f"/api/v1/orders/statements/{st['id']}/confirm", headers=auth_headers)
    assert conf.status_code == 200
    assert client.patch(f"/api/v1/orders/{order['id']}/cancel", headers=auth_headers).status_code == 400
    assert client.delete(f"/api/v1/orders/{order['id']}", headers=auth_headers).status_code == 400

    # 直接在收款流水针对该订单收款 600 -> 月结账单待收自动同步为 400，状态变 PARTIAL
    pay = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "600.00", "pay_method": "bank_transfer"},
    )
    assert pay.status_code == 201
    st_detail = client.get(f"/api/v1/orders/statements/{st['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(st_detail["paid_amount"]) == Decimal("600.00")
    assert Decimal(st_detail["unpaid_amount"]) == Decimal("400.00")
    assert st_detail["status"] == "PARTIAL"

    # 严格财务快照：已确认账单发生事后退款时，原对账单金额与状态保留快照不被静默覆盖
    ref = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "200.00", "refund_method": "bank_transfer"},
    )
    assert ref.status_code == 201
    st_after_ref = client.get(f"/api/v1/orders/statements/{st['id']}", headers=auth_headers).get_json()["data"]
    assert Decimal(st_after_ref["receivable_amount"]) == Decimal("1000.00")
    assert Decimal(st_after_ref["paid_amount"]) == Decimal("600.00")
    assert st_after_ref["status"] == "PARTIAL"


def test_sample_reverse_idempotency_po_locks_and_subcent_payment_guard(client, auth_headers):
    """P1-1, P1-3 & P2-2: 打样取消回库幂等防双倍回库；采购单部分入库禁改运费/全部入库禁重入；0.001元假收款拦截。"""
    m = _seed_master_data(client, auth_headers)
    exp = (date.today() + timedelta(days=180)).isoformat()

    # 1. 采购单分批入库后禁止改运费，全部入库后禁止重复入库
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup1"]["id"],
            "warehouse_id": m["wh"]["id"],
            "shipping_fee": "50.00",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "10", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    po_item_id = po["items"][0]["id"]

    rec1 = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-PO-001",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "4",
                    "batch_no": "LOT-SMP-01",
                    "goods_name": "辅酶Q10",
                    "spec": "1kg/桶",
                    "weight": "4",
                    "expire_date": exp,
                }
            ],
        },
    )
    assert rec1.status_code == 200
    batch_id = rec1.get_json()["data"]["received_batches"][0]["id"]

    # 部分入库后修改运费 -> 400 拦截
    mod_freight = client.put(
        f"/api/v1/purchases/{po['id']}",
        headers=auth_headers,
        json={"shipping_fee": "999.00"},
    )
    assert mod_freight.status_code == 400

    # 收完剩余 6kg -> ALL_INBOUND
    rec2 = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-PO-002",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "6",
                    "batch_no": "LOT-SMP-01",
                    "goods_name": "辅酶Q10",
                    "spec": "1kg/桶",
                    "weight": "6",
                    "expire_date": exp,
                }
            ],
        },
    )
    assert rec2.status_code == 200

    # 全部入库后再次调用入库 -> 400 拦截
    rec_dup = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-PO-003",
            "items": [
                {
                    "purchase_item_id": po_item_id,
                    "inbound_qty": "1",
                    "batch_no": "LOT-SMP-01",
                    "goods_name": "辅酶Q10",
                    "spec": "1kg/桶",
                    "weight": "1",
                    "expire_date": exp,
                }
            ],
        },
    )
    assert rec_dup.status_code == 400

    # 2. 打样单寄出扣减 500g (=0.5kg)，取消回库后若重复调用 reverse_sample_outbound 绝不双倍加库存
    smp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": m["cust"]["id"],
            "warehouse_id": m["wh"]["id"],
            "tracking_no": "SF-SMP-001",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "500", "unit": "g", "sample_fee": "0"}],
        },
    )
    assert smp.status_code == 201
    smp_data = smp.get_json()["data"]
    db.session.expire_all()
    assert Decimal(db.session.get(InventoryBatch, batch_id).available_qty) == Decimal("9.5000")

    cancel_smp = client.patch(
        f"/api/v1/fulfillment/samples/{smp_data['id']}/status",
        headers=auth_headers,
        json={"status": "CANCELLED"},
    )
    assert cancel_smp.status_code == 200
    db.session.expire_all()
    assert Decimal(db.session.get(InventoryBatch, batch_id).available_qty) == Decimal("10.0000")

    # 再次直接调用底层冲销方法验证严格幂等（返回值应为 0，库存保持 10.0000 不变）
    extra_restored = InventoryService().reverse_sample_outbound(
        company_id=db.session.get(InventoryBatch, batch_id).company_id,
        sample_id=smp_data["id"],
        commit=True,
    )
    assert extra_restored == Decimal("0.0000")
    db.session.expire_all()
    assert Decimal(db.session.get(InventoryBatch, batch_id).available_qty) == Decimal("10.0000")

    # 3. 0.001 元超精度假收款在 Schema 层被 422 拦截
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    subcent_pay = client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": order["id"], "pay_amount": "0.001", "pay_method": "bank_transfer"},
    )
    assert subcent_pay.status_code == 422


def test_sales_cannot_view_suppliers_or_dropship_supplier_name(client, auth_headers):
    """销售角色不可访问供应商档案/联系人/报价接口，且在代发发货单中自动脱敏供应商信息。"""
    m = _seed_master_data(client, auth_headers)

    # 初始化预设岗位角色并找到 sales 角色
    roles_resp = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next((r for r in roles_resp if r["role_code"] == "sales"), None)
    if sales_role is None:
        client.post("/api/v1/auth/roles/seed-presets", headers=auth_headers)
        roles_resp = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
        sales_role = next(r for r in roles_resp if r["role_code"] == "sales")

    emp = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "销售小王",
            "gender": "男",
            "id_card": "140101199501011234",
            "phone": "13900139001",
            "address": "山西太原",
        },
    ).get_json()["data"]
    user_resp = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_no_sup",
            "password": "Password123!",
            "employee_id": emp["id"],
            "role_ids": [sales_role["id"]],
        },
    )
    assert user_resp.status_code == 201

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"company_code": "XC001", "username": "sales_no_sup", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    sales_token = login_resp.get_json()["data"]["access_token"]
    sales_headers = {"Authorization": f"Bearer {sales_token}"}

    # 1. 销售员访问供应商列表、详情、联系人、报价台账 -> 全部 403
    assert client.get("/api/v1/partners/suppliers", headers=sales_headers).status_code == 403
    assert client.get(f"/api/v1/partners/suppliers/{m['sup1']['id']}", headers=sales_headers).status_code == 403
    assert client.get(f"/api/v1/partners/suppliers/{m['sup1']['id']}/contacts", headers=sales_headers).status_code == 403
    assert client.get("/api/v1/partners/supplier-quotes", headers=sales_headers).status_code == 403

    # 2. 销售员名下订单由供应商代发 -> 管理员可见供应商名，销售员看到的发货单自动脱敏供应商字段
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "employee_id": emp["id"],
            "paid": True,
            "settlement_type": "PREPAID",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "1", "unit": "kg", "unit_price": "500.00"}],
        },
    ).get_json()["data"]
    ship_resp = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "delivery_type": "DROP_SHIP",
            "supplier_id": m["sup1"]["id"],
            "logistics_company": "顺丰速运",
            "shipping_cost": "18.00",
            "items": [
                {
                    "order_item_id": order["items"][0]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "drop_ship_cost_price": "200.00",
                }
            ],
        },
    )
    assert ship_resp.status_code == 201

    admin_dn = client.get(
        f"/api/v1/fulfillment/deliveries?order_id={order['id']}", headers=auth_headers
    ).get_json()["data"]["items"][0]
    assert admin_dn["supplier_name"] == "审计供应商甲"

    sales_dn = client.get(
        f"/api/v1/fulfillment/deliveries?order_id={order['id']}", headers=sales_headers
    ).get_json()["data"]["items"][0]
    assert sales_dn["supplier_id"] is None
    assert sales_dn["supplier_name"] == ""


def test_dashboard_cogs_unit_conversion_return_quality_and_reconciliation(client, auth_headers):
    """经营看板：g/kg 单位折算不放大千倍；仅良品退货冲减成本（报损不冲减）；顶部汇总与销售排行/主体汇总完全对账。"""
    m = _seed_master_data(client, auth_headers)
    exp = (date.today() + timedelta(days=180)).isoformat()

    # 入库 sku_kg（base_unit='kg'），采购单价 200 元/kg
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_kg"]["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-DASH-01",
            "qty": "10",
            "purchase_price": "200.00",
            "expire_date": exp,
        },
    )

    # 1. 下单 500 g（成交额 150 元）-> 真实成本应为 0.5kg * 200 = 100.00 元（而非 500 * 200 = 100,000 元！）
    o1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "settlement_type": "PREPAID",
            "items": [
                {
                    "sku_id": m["sku_kg"]["id"],
                    "quantity": "500",
                    "unit": "g",
                    "unit_price": "0.3000",
                }
            ],
        },
    ).get_json()["data"]

    # 2. 下单 2 kg（成交额 600 元，成本 400 元），整单发货（运费 20 元），再退 1 kg（报损销毁 quality_status=3）
    o2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "settlement_type": "PREPAID",
            "items": [
                {
                    "sku_id": m["sku_kg"]["id"],
                    "quantity": "2",
                    "unit": "kg",
                    "unit_price": "300.00",
                }
            ],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "20.00",
        },
    ).status_code == 201
    # 报损退货 1 kg 并退款 300 元 -> 因报损无法二次销售，成本不得冲减，总成本仍为 100 + 400 = 500 元
    ret_scrap = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": o2["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {
                    "order_item_id": o2["items"][0]["id"],
                    "return_qty": "1",
                    "return_type": 1,
                    "quality_status": 3,
                }
            ],
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o2["id"], "return_id": ret_scrap["id"], "refund_amount": "300.00"},
    ).status_code == 201

    dash = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert Decimal(dash["gmv"]) == Decimal("750.00")
    assert Decimal(dash["refund_amount"]) == Decimal("300.00")
    assert Decimal(dash["net_sales"]) == Decimal("450.00")
    assert Decimal(dash["cogs"]) == Decimal("500.00")  # 100 + 400（报损不冲减成本！）
    assert Decimal(dash["shipping_cost"]) == Decimal("20.00")
    assert Decimal(dash["gross_profit"]) == Decimal("-70.00")  # 450 - 500 - 20

    # 校验：各经营主体毛利之和 == 销售净业绩排行毛利之和 == 顶部商品毛利
    ent_gp_sum = sum((Decimal(e["gross_profit"]) for e in dash["entity_breakdown"]), Decimal("0.00"))
    assert ent_gp_sum == Decimal(dash["gross_profit"])

    perf = client.get("/api/v1/orders/sales-performance", headers=auth_headers).get_json()["data"]
    perf_gp_sum = sum((Decimal(p["gross_profit"]) for p in perf), Decimal("0.00"))
    assert perf_gp_sum == Decimal(dash["gross_profit"])

    # SKU 动销排行：500g + 2kg 统一折算为 2.5000 kg（而非 502！）
    vel = client.get("/api/v1/reports/sku-velocity", headers=auth_headers).get_json()["data"]
    assert Decimal(vel[0]["total_qty"]) == Decimal("2.5000")
    assert vel[0]["base_unit"] == "kg"
    assert o1["id"] > 0


def test_dashboard_uses_actual_shipped_sku_batch_cost_for_substituted_deliveries(client, auth_headers):
    """仓库多对1换品发货后，经营看板与销售排行自动切换为实际发货商品的真实批次成本（而非下单快照）。"""
    m = _seed_master_data(client, auth_headers)
    exp = (date.today() + timedelta(days=180)).isoformat()

    # 新增第二种辅料 SKU（麦芽糊精，20元/kg）
    spu2 = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={"product_name": "麦芽糊精"},
    ).get_json()["data"]
    sku_malto = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={"product_id": spu2["id"], "sku_code": "MALTO-1KG", "package_size": "1kg/袋", "base_unit": "kg"},
    ).get_json()["data"]

    # 入库：主料 200元/kg，辅料 20元/kg
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku_kg"]["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-ACT-A",
            "qty": "5",
            "purchase_price": "200.00",
            "expire_date": exp,
        },
    )
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": sku_malto["id"],
            "supplier_id": m["sup1"]["id"],
            "batch_no": "LOT-ACT-B",
            "qty": "5",
            "purchase_price": "20.00",
            "expire_date": exp,
        },
    )

    # 下单 1kg 主料（成交 300 元，下单快照成本 200 元）
    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": True,
            "settlement_type": "PREPAID",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "1", "unit": "kg", "unit_price": "300.00"}],
        },
    ).get_json()["data"]

    # 发货前：按订单快照预估成本 200.00
    dash_before = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert Decimal(dash_before["cogs"]) == Decimal("200.00")

    # 仓库实际多对 1 拆包发：500g 主料(100元) + 500g 麦芽糊精(10元)，物流费 10 元，标记发齐
    ship = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "10.00",
            "mark_completed": True,
            "items": [
                {"order_item_id": order["items"][0]["id"], "sku_id": m["sku_kg"]["id"], "quantity": "500", "unit": "g"},
                {"order_item_id": order["items"][0]["id"], "sku_id": sku_malto["id"], "quantity": "500", "unit": "g"},
            ],
        },
    )
    assert ship.status_code == 201

    # 发货后：看板成本自动切换为真实实发成本 100 + 10 = 110.00，毛利 = 300 - 110 - 10 = 180.00
    dash_after = client.get("/api/v1/reports/dashboard", headers=auth_headers).get_json()["data"]
    assert Decimal(dash_after["cogs"]) == Decimal("110.00")
    assert Decimal(dash_after["gross_profit"]) == Decimal("180.00")

    perf = client.get("/api/v1/orders/sales-performance", headers=auth_headers).get_json()["data"]
    assert Decimal(perf[0]["cost_amount"]) == Decimal("110.00")
    assert Decimal(perf[0]["gross_profit"]) == Decimal("180.00")


def test_shopless_employee_cannot_claim_public_customer(client, auth_headers):
    """无归属店铺的员工不可认领公海客户（无论是否传 shop_id 均被拒绝）；有归属店铺的员工可正常认领。"""
    m = _seed_master_data(client, auth_headers)

    # 初始化预设岗位角色并找到 sales 角色
    roles_resp = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
    sales_role = next((r for r in roles_resp if r["role_code"] == "sales"), None)
    if sales_role is None:
        client.post("/api/v1/auth/roles/seed-presets", headers=auth_headers)
        roles_resp = client.get("/api/v1/auth/roles", headers=auth_headers).get_json()["data"]
        sales_role = next(r for r in roles_resp if r["role_code"] == "sales")

    # 员工 A：归属店铺 m["shop"]
    emp_a = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "有店业务甲",
            "gender": "男",
            "id_card": "140101199502021111",
            "phone": "13900139111",
            "address": "山西太原",
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"employee_id": emp_a["id"], "shop_id": m["shop"]["id"]},
    ).status_code == 201
    assert client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_with_shop",
            "password": "Password123!",
            "employee_id": emp_a["id"],
            "role_ids": [sales_role["id"]],
        },
    ).status_code == 201

    # 员工 B：无归属店铺的销售员
    emp_b = client.post(
        "/api/v1/org/employees",
        headers=auth_headers,
        json={
            "name": "无店业务乙",
            "gender": "女",
            "id_card": "140101199603032222",
            "phone": "13900139222",
            "address": "山西太原",
        },
    ).get_json()["data"]
    assert client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "sales_no_shop",
            "password": "Password123!",
            "employee_id": emp_b["id"],
            "role_ids": [sales_role["id"]],
        },
    ).status_code == 201

    token_a = client.post(
        "/api/v1/auth/login",
        json={"company_code": "XC001", "username": "sales_with_shop", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    headers_a = {"Authorization": f"Bearer {token_a}"}

    token_b = client.post(
        "/api/v1/auth/login",
        json={"company_code": "XC001", "username": "sales_no_shop", "password": "Password123!"},
    ).get_json()["data"]["access_token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # 1. 在 m["shop"] 下新建客户并释放到公海
    cust = client.post(
        "/api/v1/partners/customers",
        headers=headers_a,
        json={
            "customer_name": "公海测试客户有限公司",
            "customer_type": 2,
            "owner_shop_id": m["shop"]["id"],
            "contact_name": "张经理",
            "contact_phone": "13800138999",
        },
    ).get_json()["data"]
    assert client.post(
        f"/api/v1/partners/customers/{cust['id']}/release",
        headers=headers_a,
    ).status_code == 200

    # 2. 无归属店铺的员工 B 无论不传 shop_id 还是传他人店铺 shop_id，均应被 403 拦截
    assert client.post(
        f"/api/v1/partners/customers/{cust['id']}/claim",
        headers=headers_b,
        json={},
    ).status_code == 403
    assert client.post(
        f"/api/v1/partners/customers/{cust['id']}/claim",
        headers=headers_b,
        json={"shop_id": m["shop"]["id"]},
    ).status_code == 403

    # 3. 客户仍停留在公海池；有归属店铺的员工 A 可正常认领回自己店铺
    ok_claim = client.post(
        f"/api/v1/partners/customers/{cust['id']}/claim",
        headers=headers_a,
        json={},
    )
    assert ok_claim.status_code == 200
    claimed = ok_claim.get_json()["data"]
    assert claimed["is_public_pool"] == 0
    assert claimed["owner_shop_id"] == m["shop"]["id"]
    assert claimed["owner_employee_id"] == emp_a["id"]


def test_follow_up_summary_reconciliation_dedup_overdue_and_delete_recalc(client, auth_headers):
    """客户跟进督导：新增归属建档人（释放公海不丢）、公海不计逾期KPI、报价/成交按客户去重、旧跟进不误报逾期、删跟进回算客户状态、店铺过滤公海动作。"""
    m = _seed_master_data(client, auth_headers)

    # 再建一个店铺 B 用于验证店铺过滤
    shop_b = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": m["shop"]["entity_id"], "shop_name": "审计店铺B", "platform": "TMALL"},
    ).get_json()["data"]

    # 1. 创建新客户 c1（归属 shop A）并记录一条已逾期的跟进，随后释放到公海
    c1 = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_name": "跟进审计客户一",
            "customer_type": 2,
            "owner_shop_id": m["shop"]["id"],
            "contact_person": "赵一",
            "phone": "13800138001",
        },
    ).get_json()["data"]
    past_dt = (date.today() - timedelta(days=2)).isoformat() + "T10:00:00"
    fu1 = client.post(
        f"/api/v1/partners/customers/{c1['id']}/follow-ups",
        headers=auth_headers,
        json={
            "follow_type": "PHONE",
            "stage": "QUOTED",
            "content": "首次报价",
            "next_follow_at": past_dt,
            "next_plan": "两天后回访",
        },
    ).get_json()["data"]
    assert fu1["is_next_overdue"] is True

    # 同一客户再写一条 QUOTED（验证按客户去重，且旧记录 fu1 不再标红逾期）
    future_dt = (date.today() + timedelta(days=3)).isoformat() + "T10:00:00"
    fu2 = client.post(
        f"/api/v1/partners/customers/{c1['id']}/follow-ups",
        headers=auth_headers,
        json={
            "follow_type": "WECHAT",
            "stage": "QUOTED",
            "content": "再次确认报价",
            "next_follow_at": future_dt,
        },
    ).get_json()["data"]
    assert fu2["is_next_overdue"] is False

    # 检查流水：旧记录 fu1 已被后续跟进覆盖，不再标红逾期
    feed = client.get(
        f"/api/v1/partners/follow-ups?customer_id={c1['id']}", headers=auth_headers
    ).get_json()["data"]["items"]
    fu1_in_feed = next(x for x in feed if x["id"] == fu1["id"])
    assert fu1_in_feed["is_next_overdue"] is False

    # 写入一条 WON 跟进，然后删除它 -> 客户阶段与 next_follow_at 应回算回 fu2
    fu3 = client.post(
        f"/api/v1/partners/customers/{c1['id']}/follow-ups",
        headers=auth_headers,
        json={"follow_type": "PHONE", "stage": "WON", "content": "误录成交"},
    ).get_json()["data"]
    assert client.delete(
        f"/api/v1/partners/follow-ups/{fu3['id']}", headers=auth_headers
    ).status_code == 200
    c1_after_del = client.get(
        f"/api/v1/partners/customers/{c1['id']}", headers=auth_headers
    ).get_json()["data"]
    assert c1_after_del["follow_stage"] == "QUOTED"
    assert c1_after_del["next_follow_at"] is not None

    # 释放 c1 到公海（shop A 下发生 1 次释放）
    assert client.post(
        f"/api/v1/partners/customers/{c1['id']}/release", headers=auth_headers
    ).status_code == 200

    # 2. 验证全局汇总：
    # - 顶部新增客户总数 == 各员工新增客户数之和（释放进公海不丢新增归属！）
    # - 公海客户 c1 不计入 overdue / stale_7d KPI
    # - 同客户 2 条 QUOTED 去重后 quoted_or_sampling_count == 1
    summary_all = client.get("/api/v1/partners/follow-ups/summary", headers=auth_headers).get_json()["data"]
    emp_new_sum = sum(int(e["new_customer_count"]) for e in summary_all["employees"])
    assert emp_new_sum == int(summary_all["overview"]["new_customers_count"])
    assert int(summary_all["overview"]["overdue_count"]) == 0
    me_row = next(e for e in summary_all["employees"] if e["follow_up_count"] > 0)
    assert me_row["quoted_or_sampling_count"] == 1
    assert me_row["release_count"] == 1

    # 3. 按店铺 B 筛选时，店铺 A 的 release_count 不应泄漏到店铺 B
    summary_b = client.get(
        f"/api/v1/partners/follow-ups/summary?shop_id={shop_b['id']}", headers=auth_headers
    ).get_json()["data"]
    assert sum(int(e["release_count"]) for e in summary_b["employees"]) == 0


def test_purchase_order_accepts_line_total_and_auto_computes_unit_price(client, auth_headers):
    """新建采购单支持直接填采购总价，后端保留精确总价并自动计算 4 位采购单价（无 1 分钱尾差）。"""
    m = _seed_master_data(client, auth_headers)
    resp = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup1"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {"sku_id": m["sku_kg"]["id"], "quantity": "0.3", "total_price": "100.00"},
            ],
        },
    )
    assert resp.status_code == 201
    po = resp.get_json()["data"]
    assert Decimal(po["total_amount"]) == Decimal("100.00")
    assert Decimal(po["items"][0]["total_price"]) == Decimal("100.00")
    assert Decimal(po["items"][0]["unit_price"]) == Decimal("333.3333")


def test_financial_reports_net_paid_refund_period_cancelled_and_excel_totals(client, auth_headers):
    """财务报表回归：先收款后退款按净已收核算、客户对账单按账期过滤、月结明细排除已取消单、业绩导出支持日期筛选、Excel含合计行与#,##0.00格式。"""
    from io import BytesIO
    from openpyxl import load_workbook

    m = _seed_master_data(client, auth_headers)
    # 设为月结客户
    assert client.put(
        f"/api/v1/partners/customers/{m['cust']['id']}",
        headers=auth_headers,
        json={"settlement_type": "MONTHLY", "monthly_due_day": 15, "credit_limit": "50000.00"},
    ).status_code == 200

    # 1. 创建两笔月结订单 o1 = ¥1000、o2 = ¥500，先生成 DRAFT 月结账单
    o1 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "1", "unit": "kg", "unit_price": "1000.00"}],
        },
    ).get_json()["data"]
    o2 = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["cust"]["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "1", "unit": "kg", "unit_price": "500.00"}],
        },
    ).get_json()["data"]

    cur_period = date.today().strftime("%Y-%m")
    gen = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": cur_period, "customer_id": m["cust"]["id"]},
    )
    assert gen.status_code == 201
    st_id = gen.get_json()["data"]["statements"][0]["id"]

    # 取消 DRAFT 账单中的 o2，然后对 o1 先收款 ¥600、再退款 ¥200 -> 净应收 800，净已收 400，待收 400
    assert client.patch(f"/api/v1/orders/{o2['id']}/cancel", headers=auth_headers).status_code == 200
    assert client.post(
        "/api/v1/orders/payments",
        headers=auth_headers,
        json={"order_id": o1["id"], "pay_amount": "600.00", "pay_method": "bank_transfer"},
    ).status_code == 201
    assert client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": o1["id"], "refund_amount": "200.00"},
    ).status_code == 201

    # 月结账单明细和导出均应排除已取消的 o2，且 o1 账务为 1000 / 200 / 800 / 400 / 400
    detail = client.get(f"/api/v1/orders/statements/{st_id}", headers=auth_headers).get_json()["data"]
    assert len(detail["orders"]) == 1
    assert Decimal(detail["receivable_amount"]) == Decimal("800.00")
    assert Decimal(detail["paid_amount"]) == Decimal("400.00")
    assert Decimal(detail["unpaid_amount"]) == Decimal("400.00")

    # 导出月结账单 Excel 并校验 10 列 + 合计行 + #,##0.00 格式
    st_xlsx = client.get(f"/api/v1/orders/statements/{st_id}/export", headers=auth_headers)
    assert st_xlsx.status_code == 200
    wb_st = load_workbook(BytesIO(st_xlsx.data))
    ws_st = wb_st.active
    assert ws_st.max_row == 3  # 表头 + 1 笔有效订单 + 合计行
    assert ws_st.cell(row=1, column=5).value == "订单总额"
    assert ws_st.cell(row=1, column=6).value == "退款金额"
    assert ws_st.cell(row=2, column=5).value == 1000.0
    assert ws_st.cell(row=2, column=6).value == 200.0
    assert ws_st.cell(row=2, column=7).value == 800.0
    assert ws_st.cell(row=2, column=8).value == 400.0
    assert ws_st.cell(row=2, column=9).value == 400.0
    assert ws_st.cell(row=2, column=9).number_format == "#,##0.00"
    assert ws_st.cell(row=3, column=1).value == "合计"
    assert ws_st.cell(row=3, column=9).value == 400.0

    # 2. 客户对账单：传历史空月份 2020-01 应为 0 笔；传 period=ALL 应含 o1 且净已收=400、待收=400
    empty_xlsx = client.get(
        f"/api/v1/reports/customers/{m['cust']['id']}/statement/export?period=2020-01",
        headers=auth_headers,
    )
    assert empty_xlsx.status_code == 200
    ws_empty = load_workbook(BytesIO(empty_xlsx.data)).active
    assert ws_empty.max_row == 2  # 表头 + 合计行（0 笔订单）

    all_xlsx = client.get(
        f"/api/v1/reports/customers/{m['cust']['id']}/statement/export?period=ALL",
        headers=auth_headers,
    )
    assert all_xlsx.status_code == 200
    ws_all = load_workbook(BytesIO(all_xlsx.data)).active
    assert ws_all.max_row == 3
    assert ws_all.cell(row=2, column=2).value == "全部历史"
    assert ws_all.cell(row=2, column=8).value == 400.0
    assert ws_all.cell(row=2, column=9).value == 400.0

    # 3. 销售净业绩表导出：按未来无订单区间筛选应为 0 行数据（仅表头 + 合计行）
    perf_empty = client.get(
        "/api/v1/reports/sales-performance/export?start_date=2099-01-01&end_date=2099-01-31",
        headers=auth_headers,
    )
    assert perf_empty.status_code == 200
    ws_perf = load_workbook(BytesIO(perf_empty.data)).active
    assert ws_perf.max_row == 2
    assert ws_perf.cell(row=2, column=1).value == "合计"
    assert ws_perf.cell(row=2, column=4).number_format == "#,##0.00"


def test_purchase_zero_cost_freight_allocation_date_validation_and_overdue_filter(client, auth_headers):
    """采购管理回归：0元赠品单运费按数量分摊入批次成本、生产日期晚于保质期被拒、跨供应商quote_id被拒、超期未到货筛选生效。"""
    m = _seed_master_data(client, auth_headers)

    # 1. 创建供应商1的报价，用供应商2下单强行绑定该 quote_id -> 400
    q1 = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={"supplier_id": m["sup1"]["id"], "sku_id": m["sku_kg"]["id"], "quote_price": "120.00"},
    ).get_json()["data"]
    bad_quote_po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup2"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"sku_id": m["sku_kg"]["id"], "quote_id": q1["id"], "quantity": "2", "total_price": "240.00"}],
        },
    )
    assert bad_quote_po.status_code == 400

    # 2. 创建 0 元赠品采购单（运费 ¥50，预计到货日为昨天 -> 触发超期提醒）
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup1"]["id"],
            "warehouse_id": m["wh"]["id"],
            "shipping_fee": "50.00",
            "expect_arrive_date": yesterday,
            "items": [{"sku_id": m["sku_kg"]["id"], "quantity": "2", "total_price": "0.00"}],
        },
    ).get_json()["data"]

    # 超期筛选应命中该采购单
    overdue_res = client.get("/api/v1/purchases?overdue_only=true", headers=auth_headers).get_json()["data"]["items"]
    assert any(p["id"] == po["id"] and p["is_overdue"] is True for p in overdue_res)

    # 3. 入库时 production_date > expire_date -> 422 拦截
    bad_date_rec = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-TEST-01",
            "items": [
                {
                    "purchase_item_id": po["items"][0]["id"],
                    "inbound_qty": "2",
                    "goods_name": "测试原料",
                    "spec": "1kg/袋",
                    "weight": "2",
                    "production_date": "2026-12-10",
                    "expire_date": "2026-01-01",
                }
            ],
        },
    )
    assert bad_date_rec.status_code == 422

    # 4. 正常入库 -> 0 元货款 + ¥50 运费 / 2kg = 批次单价 ¥25.0000/kg
    ok_rec = client.post(
        f"/api/v1/purchases/{po['id']}/receive",
        headers=auth_headers,
        json={
            "tracking_no": "SF-TEST-02",
            "items": [
                {
                    "purchase_item_id": po["items"][0]["id"],
                    "inbound_qty": "2",
                    "goods_name": "测试原料",
                    "spec": "1kg/袋",
                    "weight": "2",
                    "production_date": "2026-01-01",
                    "expire_date": "2027-01-01",
                }
            ],
        },
    )
    assert ok_rec.status_code == 200
    batch = ok_rec.get_json()["data"]["received_batches"][0]
    assert Decimal(batch["purchase_price"]) == Decimal("25.0000")









