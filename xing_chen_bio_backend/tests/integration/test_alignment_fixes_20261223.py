"""Regression tests for all backend & contract fixes from the 2026-12-23 full-stack alignment audit."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook


def _login(client, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.get_json()
    token = resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create_user_with_perms(
    client,
    admin_headers: dict[str, str],
    *,
    username: str,
    perm_codes: list[str],
    data_scope: str = "SELF",
    employee_id: int | None = None,
) -> tuple[dict, dict[str, str]]:
    perms = client.get("/api/v1/auth/permissions", headers=admin_headers).get_json()["data"]
    perm_map = {p["perm_code"]: p["id"] for p in perms}
    role = client.post(
        "/api/v1/auth/roles",
        headers=admin_headers,
        json={"role_code": f"r_{username}", "role_name": f"角色-{username}", "data_scope": data_scope},
    ).get_json()["data"]
    if perm_codes:
        r_p = client.post(
            f"/api/v1/auth/roles/{role['id']}/permissions",
            headers=admin_headers,
            json={"ids": [perm_map[c] for c in perm_codes]},
        )
        assert r_p.status_code == 200, r_p.get_json()
    user = client.post(
        "/api/v1/auth/users",
        headers=admin_headers,
        json={
            "username": username,
            "password": "Password123!",
            "employee_id": employee_id,
            "data_scope": data_scope,
            "role_ids": [role["id"]],
        },
    ).get_json()["data"]
    return user, _login(client, username, "Password123!")


def _create_employee(client, headers: dict[str, str], name: str, phone: str, seq: int) -> dict:
    resp = client.post(
        "/api/v1/org/employees",
        headers=headers,
        json={
            "name": name,
            "gender": "男",
            "id_card": f"11010119900101{seq:04d}",
            "phone": phone,
            "address": f"上海市浦东新区测试路{seq}号",
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def _seed_env(client, headers: dict[str, str], suffix: str) -> dict:
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"对齐主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"对齐店铺-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh1 = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"AL1-{suffix}", "warehouse_name": f"对齐仓1-{suffix}"},
    ).get_json()["data"]
    wh2 = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"AL2-{suffix}", "warehouse_name": f"对齐仓2-{suffix}"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=headers,
        json={"supplier_code": f"SUP-AL-{suffix}", "supplier_name": f"对齐供应商-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=headers, json={"product_name": f"对齐原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"AL-{suffix}-01",
            "package_size": "1kg/袋",
            "base_unit": "kg",
            "aux_unit": "袋",
            "unit_conversion": "1.0000",
        },
    ).get_json()["data"]
    return {"ent": ent, "shop": shop, "wh1": wh1, "wh2": wh2, "sup": sup, "spu": spu, "sku": sku}


def test_p0_1_customer_credit_rbac_guard(client, auth_headers):
    """P0-1: 无 finance:write 的业务员不能开通月结或设置/修改授信额度与结清日；财务与超管可以。"""
    m = _seed_env(client, auth_headers, "CR1")
    emp_s = _create_employee(client, auth_headers, "销售授信测试", "13800001001", 1001)
    emp_f = _create_employee(client, auth_headers, "财务授信测试", "13800001002", 1002)
    client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"employee_id": emp_s["id"], "shop_id": m["shop"]["id"]},
    )
    _, sales_h = _create_user_with_perms(
        client,
        auth_headers,
        username="al_sales_cr",
        perm_codes=["customer:write", "order:write"],
        data_scope="SELF",
        employee_id=emp_s["id"],
    )
    _, fin_h = _create_user_with_perms(
        client,
        auth_headers,
        username="al_fin_cr",
        perm_codes=["customer:write", "finance:write"],
        data_scope="COMPANY",
        employee_id=emp_f["id"],
    )

    # 1. 业务员新建月结客户 -> 403
    r_m = client.post(
        "/api/v1/partners/customers",
        headers=sales_h,
        json={
            "customer_type": 2,
            "customer_name": "非法月结客户",
            "settlement_type": "MONTHLY",
            "credit_limit": "50000.00",
        },
    )
    assert r_m.status_code == 403, r_m.get_json()

    # 2. 业务员新建现结但带授信额度 -> 403
    r_c = client.post(
        "/api/v1/partners/customers",
        headers=sales_h,
        json={
            "customer_type": 2,
            "customer_name": "非法授信现结客户",
            "settlement_type": "PREPAID",
            "credit_limit": "1000.00",
        },
    )
    assert r_c.status_code == 403, r_c.get_json()

    # 3. 业务员正常新建现结客户 -> 201
    r_ok = client.post(
        "/api/v1/partners/customers",
        headers=sales_h,
        json={"customer_type": 2, "customer_name": "合规现结客户", "phone": "13900001111"},
    )
    assert r_ok.status_code == 201, r_ok.get_json()
    cust_id = r_ok.get_json()["data"]["id"]

    # 4. 业务员仅编辑名称/电话 -> 200
    r_upd_ok = client.put(
        f"/api/v1/partners/customers/{cust_id}",
        headers=sales_h,
        json={"phone": "13900002222", "settlement_type": "PREPAID", "credit_limit": "0.00", "monthly_due_day": 15},
    )
    assert r_upd_ok.status_code == 200, r_upd_ok.get_json()

    # 5. 业务员尝试改月结 / 授信额度 / 结清日 -> 403
    for bad_body in (
        {"settlement_type": "MONTHLY"},
        {"credit_limit": "20000.00"},
        {"monthly_due_day": 25},
    ):
        r_bad = client.put(f"/api/v1/partners/customers/{cust_id}", headers=sales_h, json=bad_body)
        assert r_bad.status_code == 403, (bad_body, r_bad.get_json())

    # 6. 财务 (finance:write) 开通月结 & 设额度 -> 200
    r_fin = client.put(
        f"/api/v1/partners/customers/{cust_id}",
        headers=fin_h,
        json={"settlement_type": "MONTHLY", "credit_limit": "30000.00", "monthly_due_day": 20},
    )
    assert r_fin.status_code == 200, r_fin.get_json()
    assert r_fin.get_json()["data"]["settlement_type"] == "MONTHLY"
    assert Decimal(r_fin.get_json()["data"]["credit_limit"]) == Decimal("30000.00")

    # 7. 业务员编辑已开通月结客户的联系电话（不动授信字段）仍应成功 -> 200
    r_sales_edit_phone = client.put(
        f"/api/v1/partners/customers/{cust_id}",
        headers=sales_h,
        json={"phone": "13900003333"},
    )
    assert r_sales_edit_phone.status_code == 200, r_sales_edit_phone.get_json()


def test_p1_12_nullable_clear_and_resigned_employee_guard(client, auth_headers):
    """P1-12: 采购单预计到货日、报价截止日、账号绑定员工传 null 可清空；报价截止日校验；离职员工不可绑定账号。"""
    m = _seed_env(client, auth_headers, "CLR")

    # 1. 采购单清空 expect_arrive_date
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh1"]["id"],
            "expect_arrive_date": "2027-01-15",
            "items": [{"sku_id": m["sku"]["id"], "quantity": "5", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    assert po["expect_arrive_date"] == "2027-01-15"
    po_clr = client.put(
        f"/api/v1/purchases/{po['id']}",
        headers=auth_headers,
        json={"expect_arrive_date": None, "remark": "待定交期"},
    )
    assert po_clr.status_code == 200, po_clr.get_json()
    assert po_clr.get_json()["data"]["expect_arrive_date"] is None

    # 2. 报价日期倒挂校验 & 清空 valid_end_date
    bad_q = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "sku_id": m["sku"]["id"],
            "quote_price": "95.00",
            "valid_start_date": "2027-05-10",
            "valid_end_date": "2027-05-01",
        },
    )
    assert bad_q.status_code == 422, bad_q.get_json()

    q = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "sku_id": m["sku"]["id"],
            "quote_price": "95.00",
            "valid_start_date": "2027-05-01",
            "valid_end_date": "2027-06-01",
        },
    ).get_json()["data"]
    assert q["valid_end_date"] == "2027-06-01"

    bad_upd_q = client.put(
        f"/api/v1/partners/supplier-quotes/{q['id']}",
        headers=auth_headers,
        json={"valid_end_date": "2027-04-01"},
    )
    assert bad_upd_q.status_code == 400, bad_upd_q.get_json()

    q_clr = client.put(
        f"/api/v1/partners/supplier-quotes/{q['id']}",
        headers=auth_headers,
        json={"valid_end_date": None},
    )
    assert q_clr.status_code == 200, q_clr.get_json()
    assert q_clr.get_json()["data"]["valid_end_date"] is None

    # 3. 账号解绑 employee_id (并吊销旧 token) + 禁止绑定离职员工
    emp_active = _create_employee(client, auth_headers, "在职员工A", "13800002001", 2001)
    emp_resigned = _create_employee(client, auth_headers, "离职员工B", "13800002002", 2002)
    client.patch(
        f"/api/v1/org/employees/{emp_resigned['id']}/status",
        headers=auth_headers,
        json={"status": 0},
    )

    bad_bind_create = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "bind_resigned_u",
            "password": "Password123!",
            "employee_id": emp_resigned["id"],
        },
    )
    assert bad_bind_create.status_code == 400, bad_bind_create.get_json()

    u, u_headers = _create_user_with_perms(
        client,
        auth_headers,
        username="al_unbind_u",
        perm_codes=[],
        data_scope="SELF",
        employee_id=emp_active["id"],
    )
    assert u["employee_id"] == emp_active["id"]

    bad_bind_upd = client.patch(
        f"/api/v1/auth/users/{u['id']}",
        headers=auth_headers,
        json={"employee_id": emp_resigned["id"]},
    )
    assert bad_bind_upd.status_code == 400, bad_bind_upd.get_json()

    unbind = client.patch(
        f"/api/v1/auth/users/{u['id']}",
        headers=auth_headers,
        json={"employee_id": None},
    )
    assert unbind.status_code == 200, unbind.get_json()
    assert unbind.get_json()["data"]["employee_id"] is None
    assert client.get("/api/v1/auth/me", headers=u_headers).status_code == 401


def test_p1_13_delete_role_cascade_unlock_and_logout(client, auth_headers):
    """P1-13 & Auth: 删除角色清理 UserRole 并刷新 token_version；/auth/logout 吊销 JWT；/auth/users/<id>/unlock 解锁。"""
    r1 = client.post(
        "/api/v1/auth/roles",
        headers=auth_headers,
        json={"role_code": "temp_del_role", "role_name": "临时角色", "data_scope": "SELF"},
    ).get_json()["data"]
    r2 = client.post(
        "/api/v1/auth/roles",
        headers=auth_headers,
        json={"role_code": "keep_role", "role_name": "保留角色", "data_scope": "SELF"},
    ).get_json()["data"]
    user = client.post(
        "/api/v1/auth/users",
        headers=auth_headers,
        json={
            "username": "al_role_del_u",
            "password": "Password123!",
            "role_ids": [r1["id"], r2["id"]],
        },
    ).get_json()["data"]
    u_headers = _login(client, "al_role_del_u", "Password123!")

    # /auth/me 同时返回 id 和 user_id
    me = client.get("/api/v1/auth/me", headers=u_headers).get_json()["data"]
    assert me["id"] == user["id"] and me["user_id"] == user["id"]

    # 删除 r1 -> UserRole 级联清理，token_version 递增，旧 JWT 失效
    del_resp = client.delete(f"/api/v1/auth/roles/{r1['id']}", headers=auth_headers)
    assert del_resp.status_code == 200
    assert client.get("/api/v1/auth/me", headers=u_headers).status_code == 401

    users_list = client.get("/api/v1/auth/users", headers=auth_headers).get_json()["data"]
    target_u = next(x for x in users_list if x["id"] == user["id"])
    assert r1["id"] not in target_u["role_ids"]
    assert r2["id"] in target_u["role_ids"]

    # 重新分配保留角色不报错
    reassign = client.post(
        f"/api/v1/auth/users/{user['id']}/roles",
        headers=auth_headers,
        json={"ids": [r2["id"]]},
    )
    assert reassign.status_code == 200

    # /auth/logout 服务端吊销 token
    u_headers2 = _login(client, "al_role_del_u", "Password123!")
    assert client.post("/api/v1/auth/logout", headers=u_headers2).status_code == 200
    assert client.get("/api/v1/auth/me", headers=u_headers2).status_code == 401

    # 连续错密锁定后，管理员 /unlock 立即解锁
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"username": "al_role_del_u", "password": "WrongPassword1!"})
    locked_try = client.post(
        "/api/v1/auth/login", json={"username": "al_role_del_u", "password": "Password123!"}
    )
    assert locked_try.status_code == 401

    unlk = client.post(f"/api/v1/auth/users/{user['id']}/unlock", headers=auth_headers)
    assert unlk.status_code == 200, unlk.get_json()
    assert unlk.get_json()["data"]["locked_until"] is None
    assert unlk.get_json()["data"]["failed_login_count"] == 0
    assert _login(client, "al_role_del_u", "Password123!")


def test_p1_14_p1_15_inventory_masking_ref_type_and_log_wh_filter(client, auth_headers):
    """P1-14 & P1-15: 销售掩码采购批次 inbound_no/tracking_no；XT/SC 衍生 ref_type；/inventory/logs 支持 warehouse_id 过滤。"""
    m = _seed_env(client, auth_headers, "INV")
    _, sales_h = _create_user_with_perms(
        client, auth_headers, username="al_inv_sales", perm_codes=["order:write"], data_scope="SELF"
    )

    cg_batch = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh1"]["id"],
            "sku_id": m["sku"]["id"],
            "inbound_type": "CG",
            "supplier_id": m["sup"]["id"],
            "qty": "10",
            "purchase_price": "88.00",
            "tracking_no": "SF-SUP-SECRET-01",
            "batch_no": "LOT-CG-MASK",
        },
    ).get_json()["data"]

    xt_batch = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh2"]["id"],
            "sku_id": m["sku"]["id"],
            "inbound_type": "XT",
            "supplier_id": m["sup"]["id"],
            "qty": "5",
            "purchase_price": "88.00",
            "batch_no": "LOT-XT-01",
        },
    ).get_json()["data"]

    # 1. 销售看采购批次：supplier_id/purchase_order_id/inbound_no/tracking_no 全掩码，底价仍可见
    s_detail = client.get(
        f"/api/v1/inventory/batches/{cg_batch['id']}", headers=sales_h
    ).get_json()["data"]
    assert s_detail["supplier_id"] is None
    assert s_detail["inbound_no"] == ""
    assert s_detail["tracking_no"] == ""
    assert Decimal(s_detail["purchase_price"]) == Decimal("88.0000")

    # 2. XT 调拨入库流水 ref_type == TRANSFER（而非 PURCHASE）
    wh2_logs = client.get(
        f"/api/v1/inventory/logs?warehouse_id={m['wh2']['id']}", headers=auth_headers
    ).get_json()["data"]
    assert wh2_logs and all(l["warehouse_id"] == m["wh2"]["id"] for l in wh2_logs)
    xt_log = next(l for l in wh2_logs if l["batch_id"] == xt_batch["id"])
    assert xt_log["ref_type"] == "TRANSFER"

    # 3. wh1 过滤不含 wh2 流水
    wh1_logs = client.get(
        f"/api/v1/inventory/logs?warehouse_id={m['wh1']['id']}", headers=auth_headers
    ).get_json()["data"]
    assert wh1_logs and all(l["warehouse_id"] == m["wh1"]["id"] for l in wh1_logs)
    assert all(l["batch_id"] != xt_batch["id"] for l in wh1_logs)


def test_p1_16_p1_17_p2_enrichment_remark_truncation_and_search(client, auth_headers):
    """P1-16/17 & P2-8: 255字 remark 安全截断；BAD_DEBT 禁现金退款；财务/退货/打样列表富化；客户名/采购单号/凭证号检索。"""
    m = _seed_env(client, auth_headers, "ENR")
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={
            "customer_type": 2,
            "customer_name": "星尘专属检索客户ABC",
            "settlement_type": "MONTHLY",
            "monthly_due_day": 15,
            "credit_limit": "50000.00",
        },
    ).get_json()["data"]
    batch = client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh1"]["id"],
            "sku_id": m["sku"]["id"],
            "inbound_type": "CG",
            "supplier_id": m["sup"]["id"],
            "qty": "50",
            "purchase_price": "20.00",
        },
    ).get_json()["data"]

    order = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": False,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "50.00"}],
        },
    ).get_json()["data"]

    # 1. 订单按客户名搜索
    ord_search = client.get("/api/v1/orders?keyword=专属检索客户ABC", headers=auth_headers).get_json()["data"]["items"]
    assert any(o["id"] == order["id"] for o in ord_search)

    # 2. 255 字原因做应收调整不溢出
    long_reason = "折" * 255
    adj = client.post(
        "/api/v1/orders/adjustments",
        headers=auth_headers,
        json={"order_id": order["id"], "amount": "10.00", "adjust_kind": "PRICE_DIFF", "reason": long_reason},
    )
    assert adj.status_code == 201, adj.get_json()
    assert len(adj.get_json()["data"]["remark"]) <= 255

    # 3. 现金退款拒绝 BAD_DEBT
    bad_ref = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "10.00", "refund_kind": "BAD_DEBT"},
    )
    assert bad_ref.status_code == 422

    # 4. 月结账单 255 字备注核销不溢出
    period = date.today().strftime("%Y-%m")
    gen = client.post(
        "/api/v1/orders/statements/generate",
        headers=auth_headers,
        json={"period": period, "customer_id": cust["id"]},
    ).get_json()["data"]
    st_id = gen["statements"][0]["id"]
    client.patch(f"/api/v1/orders/statements/{st_id}/confirm", headers=auth_headers)
    settle = client.post(
        f"/api/v1/orders/statements/{st_id}/settle",
        headers=auth_headers,
        json={"pay_amount": "100.00", "pay_method": "BANK", "remark": "核" * 255},
    )
    assert settle.status_code == 200, settle.get_json()

    # 5. 收款、退款列表返回富化的 order_no / customer_name
    pays = client.get("/api/v1/orders/payments", headers=auth_headers).get_json()["data"]["items"]
    pay_row = next(p for p in pays if p["order_id"] == order["id"])
    assert pay_row["order_no"] == order["order_no"]
    assert pay_row["customer_name"] == "星尘专属检索客户ABC"
    assert len(pay_row["remark"]) <= 255

    refs = client.get("/api/v1/orders/refunds", headers=auth_headers).get_json()["data"]["items"]
    ref_row = next(r for r in refs if r["order_id"] == order["id"])
    assert ref_row["order_no"] == order["order_no"]
    assert ref_row["customer_name"] == "星尘专属检索客户ABC"

    # 6. 销售退货列表含 order_no；打样列表含 warehouse_name
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "items": [{"order_item_id": order["items"][0]["id"], "return_qty": "1", "return_type": 2}],
        },
    ).get_json()["data"]
    ret_list = client.get("/api/v1/fulfillment/returns", headers=auth_headers).get_json()["data"]["items"]
    ret_row = next(r for r in ret_list if r["id"] == ret["id"])
    assert ret_row["order_no"] == order["order_no"]

    smp = client.post(
        "/api/v1/fulfillment/samples",
        headers=auth_headers,
        json={
            "shop_id": m["shop"]["id"],
            "customer_id": cust["id"],
            "warehouse_id": m["wh1"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg"}],
        },
    ).get_json()["data"]
    assert smp["warehouse_name"] == m["wh1"]["warehouse_name"]

    # 7. 采购退货按 purchase_no 检索；供应商索赔按核销凭证号 ref_no 检索
    po = client.post(
        "/api/v1/purchases",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh1"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "5", "unit_price": "20.00"}],
        },
    ).get_json()["data"]
    pr = client.post(
        "/api/v1/purchases/returns",
        headers=auth_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh1"]["id"],
            "purchase_order_id": po["id"],
            "items": [{"sku_id": m["sku"]["id"], "batch_id": batch["id"], "quantity": "1"}],
        },
    ).get_json()["data"]
    pr_search = client.get(
        f"/api/v1/purchases/returns?keyword={po['purchase_no']}", headers=auth_headers
    ).get_json()["data"]["items"]
    assert any(r["id"] == pr["id"] for r in pr_search)

    claim = client.post(
        "/api/v1/purchases/claims",
        headers=auth_headers,
        json={"supplier_id": m["sup"]["id"], "claim_type": "DEDUCT", "amount": "50.00", "reason": "质量折让"},
    ).get_json()["data"]
    client.post(
        f"/api/v1/purchases/claims/{claim['id']}/settle",
        headers=auth_headers,
        json={"amount": "20.00", "method": "CASH_RECEIVED", "ref_no": "VOUCHER-XYZ-9988"},
    )
    cl_search = client.get(
        "/api/v1/purchases/claims?keyword=VOUCHER-XYZ-9988", headers=auth_headers
    ).get_json()["data"]["items"]
    assert any(c["id"] == claim["id"] for c in cl_search)


def test_p2_guards_sales_perf_catalog_open_docs_pool_suppliers_self_and_excel(client, auth_headers):
    """P2 全量后端校验：业绩366天上限、停用SPU过滤、打样/报价阻断SKU删除、跟进排除公海、供应商下拉权限、SELF归属、赠品4位小数导出。"""
    m = _seed_env(client, auth_headers, "P2G")

    # 1. sales-performance 超 366 天 -> 422
    r_366 = client.get(
        "/api/v1/orders/sales-performance?start_date=2025-01-01&end_date=2026-12-31",
        headers=auth_headers,
    )
    assert r_366.status_code == 422

    # 2. 生效供应商报价阻断 SKU 删除 -> 400
    q = client.post(
        "/api/v1/partners/supplier-quotes",
        headers=auth_headers,
        json={"supplier_id": m["sup"]["id"], "sku_id": m["sku"]["id"], "quote_price": "50.00"},
    ).get_json()["data"]
    assert client.delete(f"/api/v1/products/skus/{m['sku']['id']}", headers=auth_headers).status_code == 400
    client.patch(f"/api/v1/partners/supplier-quotes/{q['id']}/void", headers=auth_headers)

    # 3. 停用 SPU 不出现在成本底价目录
    cat_before = client.get("/api/v1/products/skus/cost-catalog", headers=auth_headers).get_json()["data"]
    assert any(c["sku_id"] == m["sku"]["id"] for c in cat_before)
    client.put(f"/api/v1/products/spus/{m['spu']['id']}", headers=auth_headers, json={"status": 0})
    cat_after = client.get("/api/v1/products/skus/cost-catalog", headers=auth_headers).get_json()["data"]
    assert all(c["sku_id"] != m["sku"]["id"] for c in cat_after)
    client.put(f"/api/v1/products/spus/{m['spu']['id']}", headers=auth_headers, json={"status": 1})

    # 4. follow_status=NO_FOLLOW 排除公海客户
    pub_c = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 3, "customer_name": "公海测试排除客户"},
    ).get_json()["data"]
    nf_items = client.get(
        "/api/v1/partners/customers?follow_status=NO_FOLLOW&page_size=200", headers=auth_headers
    ).get_json()["data"]["items"]
    assert all(c["id"] != pub_c["id"] for c in nf_items)

    # 5. GET /partners/suppliers 对 claim:read / purchase:return 放行，对纯 sales 拦截
    _, claim_h = _create_user_with_perms(
        client, auth_headers, username="al_claim_r", perm_codes=["claim:read"], data_scope="COMPANY"
    )
    _, pure_sales_h = _create_user_with_perms(
        client, auth_headers, username="al_pure_s", perm_codes=["order:write"], data_scope="SELF"
    )
    assert client.get("/api/v1/partners/suppliers", headers=claim_h).status_code == 200
    assert client.get("/api/v1/partners/suppliers", headers=pure_sales_h).status_code == 403

    # 6. SELF 用户在他人主责店铺下单归属到本人，防止创建即不可见；显式传他人 employee_id -> 403
    emp_mgr = _create_employee(client, auth_headers, "店长A", "13800003001", 3001)
    emp_rep = _create_employee(client, auth_headers, "业务员B", "13800003002", 3002)
    client.post(
        "/api/v1/org/shop-charges",
        headers=auth_headers,
        json={"employee_id": emp_mgr["id"], "shop_id": m["shop"]["id"]},
    )
    _, rep_h = _create_user_with_perms(
        client,
        auth_headers,
        username="al_self_rep",
        perm_codes=["order:write", "customer:write"],
        data_scope="SELF",
        employee_id=emp_rep["id"],
    )
    own_cust = client.post(
        "/api/v1/partners/customers",
        headers=rep_h,
        json={"customer_type": 2, "customer_name": "业务员B私有客户"},
    ).get_json()["data"]
    # 尝试替别人录单 -> 403
    r_forbid = client.post(
        "/api/v1/orders",
        headers=rep_h,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": own_cust["id"],
            "employee_id": emp_mgr["id"],
            "paid": True,
            "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"}],
        },
    )
    assert r_forbid.status_code == 403

    # 不传 employee_id -> 归属本人且本人可见
    r_self = client.post(
        "/api/v1/orders",
        headers=rep_h,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": own_cust["id"],
            "paid": True,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "1", "unit": "kg", "unit_price": "100.00"},
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "1",
                    "unit": "kg",
                    "line_type": "GIFT",
                    "line_reason": "随货赠品",
                    "manual_cost_price": "12.3456",
                },
            ],
        },
    )
    assert r_self.status_code == 201, r_self.get_json()
    self_order = r_self.get_json()["data"]
    assert self_order["employee_id"] == emp_rep["id"]
    assert self_order["attribution_source"] == "self_scope"
    assert client.get(f"/api/v1/orders/{self_order['id']}", headers=rep_h).status_code == 200

    # 7. 赠品导出 Excel 第 14 列（单位成本）保留 4 位小数格式 #,##0.0000，第 15 列为 #,##0.00
    exp_resp = client.get("/api/v1/reports/gift-summary/export", headers=auth_headers)
    assert exp_resp.status_code == 200
    wb = load_workbook(BytesIO(exp_resp.data))
    ws = wb.active
    assert ws.cell(row=2, column=14).number_format == "#,##0.0000"
    assert ws.cell(row=2, column=15).number_format == "#,##0.00"
