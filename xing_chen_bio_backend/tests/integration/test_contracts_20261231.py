from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO
import json

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.constants import (
    ContractDirection,
    ContractSettlementType,
    ContractTaxMode,
    CustomerFollowStage,
    DataScope,
)
from app.extensions import db
from app.models.auth import AuditLog, Role, UserAccount, UserRole
from app.models.contract import Contract, ContractItem
from app.models.org import Employee, EmployeeShopCharge
from app.utils.contract_util import (
    amount_to_cny_upper,
    clauses_differ_from_template,
    compute_contract_totals,
    evaluate_approval_reasons,
    tax_rate_for_mode,
    validate_signed_scan_bytes,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0", "零元整"),
        ("0.00", "零元整"),
        ("0.50", "伍角"),
        ("0.05", "伍分"),
        ("0.56", "伍角陆分"),
        ("1.00", "壹元整"),
        ("10.00", "壹拾元整"),
        ("100.00", "壹佰元整"),
        ("1005.00", "壹仟零伍元整"),
        ("1050.00", "壹仟零伍拾元整"),
        ("10050.00", "壹万零伍拾元整"),
        ("100000.00", "壹拾万元整"),
        ("100000.50", "壹拾万元伍角"),
        ("100000.05", "壹拾万元零伍分"),
        ("12345.67", "壹万贰仟叁佰肆拾伍元陆角柒分"),
        ("100010000.00", "壹亿零壹万元整"),
        ("100000001.00", "壹亿零壹元整"),
    ],
)
def test_amount_to_cny_upper_edge_cases(raw: str, expected: str):
    assert amount_to_cny_upper(Decimal(raw)) == expected


def test_amount_to_cny_upper_rejects_negative():
    with pytest.raises(ValueError):
        amount_to_cny_upper(Decimal("-0.01"))


def test_contract_domain_math_and_approval_rules():
    assert tax_rate_for_mode(ContractTaxMode.TAX_INCLUDED_13.value) == Decimal("13.00")
    assert tax_rate_for_mode(ContractTaxMode.TAX_INCLUDED_3.value) == Decimal("3.00")
    assert tax_rate_for_mode(ContractTaxMode.TAX_INCLUDED_1.value) == Decimal("1.00")
    assert tax_rate_for_mode(ContractTaxMode.TAX_EXCLUDED.value) == Decimal("0.00")
    assert tax_rate_for_mode(ContractTaxMode.TAX_INCLUDED_13.value, Decimal("6")) == Decimal("6.00")
    with pytest.raises(ValueError):
        tax_rate_for_mode("UNKNOWN")

    qty, amt, cn = compute_contract_totals(
        [
            {"quantity": Decimal("10.5000"), "unit_price": Decimal("123.4567")},
            {"quantity": Decimal("2.0000"), "unit_price": Decimal("500.0000")},
        ]
    )
    assert qty == Decimal("12.5000")
    assert amt == Decimal("2296.30")
    assert cn == "贰仟贰佰玖拾陆元叁角"

    tpl_clauses = [{"title": "一、质量", "body": "符合COA标准"}]
    assert not clauses_differ_from_template(
        [{"title": " 一、质量 ", "body": "符合COA标准 "}], tpl_clauses
    )
    assert clauses_differ_from_template(
        [{"title": "一、质量", "body": "改为30天质保"}], tpl_clauses
    )

    assert (
        evaluate_approval_reasons(
            direction=ContractDirection.SALES.value,
            settlement_type=ContractSettlementType.PREPAID.value,
            total_amount=Decimal("50000.00"),
            clauses_modified=False,
            approval_threshold=Decimal("50000.00"),
        )
        == []
    )
    reasons = evaluate_approval_reasons(
        direction=ContractDirection.SALES.value,
        settlement_type=ContractSettlementType.MONTHLY.value,
        total_amount=Decimal("60000.00"),
        clauses_modified=True,
        approval_threshold=Decimal("50000.00"),
        customer_credit_limit=Decimal("80000.00"),
        customer_unpaid=Decimal("30000.00"),
    )
    assert len(reasons) == 4


def test_validate_signed_scan_bytes_magic_and_limits():
    assert validate_signed_scan_bytes("signed.pdf", b"%PDF-1.7\nbody", 1024) == (
        ".pdf",
        "application/pdf",
    )
    assert validate_signed_scan_bytes("scan.png", b"\x89PNG\r\n\x1a\nxxxx", 1024) == (
        ".png",
        "image/png",
    )
    assert validate_signed_scan_bytes("scan.jpeg", b"\xff\xd8\xff\xe0xxxx", 1024) == (
        ".jpg",
        "image/jpeg",
    )
    assert validate_signed_scan_bytes("scan.webp", b"RIFF1234WEBPVP8 ", 1024) == (
        ".webp",
        "image/webp",
    )

    with pytest.raises(ValueError):
        validate_signed_scan_bytes("evil.exe", b"MZ\x90\x00", 1024)
    with pytest.raises(ValueError):
        validate_signed_scan_bytes("fake.pdf", b"<html>not a pdf</html>", 1024)
    with pytest.raises(ValueError):
        validate_signed_scan_bytes("huge.pdf", b"%PDF-" + b"x" * 2048, 1024)
    with pytest.raises(ValueError):
        validate_signed_scan_bytes("empty.pdf", b"", 1024)


def _make_role_user(
    client,
    app,
    role_code: str,
    username: str,
    shop_ids: list[int] | None = None,
):
    scope_map = {
        "sales": DataScope.SELF.value,
        "shop_manager": DataScope.SHOP.value,
        "sales_manager": DataScope.COMPANY.value,
        "purchaser": DataScope.COMPANY.value,
        "warehouse": DataScope.COMPANY.value,
        "finance": DataScope.COMPANY.value,
    }
    with app.app_context():
        emp = Employee(name=f"员工-{username}", status=1)
        db.session.add(emp)
        db.session.flush()
        for sid in shop_ids or []:
            db.session.add(
                EmployeeShopCharge(
                    employee_id=emp.id,
                    shop_id=sid,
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


def _seed_contract_master(client, auth_headers, suffix: str = "CT"):
    ent = client.post(
        "/api/v1/org/entities",
        headers=auth_headers,
        json={
            "entity_name": f"星尘生物科技-{suffix}有限公司",
            "taxpayer_type": "GENERAL",
            "tax_no": f"91610100MA{suffix[:6]}",
            "legal_person": "张总",
            "bank_name": "招商银行西安高新支行",
            "bank_account": "6225880012345678",
            "contact_person": "陈财务",
            "contact_phone": "13800001111",
            "address": "陕西省西安市高新区锦业路1号",
        },
    ).get_json()["data"]
    shop1 = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={
            "entity_id": ent["id"],
            "shop_name": f"线下直营部-{suffix}",
            "platform": "OFFLINE",
        },
    ).get_json()["data"]
    shop2 = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={
            "entity_id": ent["id"],
            "shop_name": f"二部店铺-{suffix}",
            "platform": "OFFLINE",
        },
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={
            "warehouse_code": f"CW{suffix[:4]}",
            "warehouse_name": f"合同测试仓-{suffix}",
            "address": "西安经开区标准原料仓3号库",
            "contact": "王仓管",
            "phone": "13900002222",
        },
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={
            "supplier_code": f"SUP-{suffix}",
            "supplier_name": f"秦岭植提原厂-{suffix}有限公司",
            "credit_code": f"916101SUP{suffix[:6]}",
            "contact_person": "李厂长",
            "contact_phone": "13700003333",
            "address": "陕西省商洛市植提工业园",
            "bank_name": "中国农业银行商洛支行",
            "bank_account": "6228480099998888",
        },
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus",
        headers=auth_headers,
        json={
            "product_name": f"白藜芦醇提取物-{suffix}",
            "cas_no": "501-36-0",
            "mesh_size": "80目",
            "grade": "食品级",
            "test_method": "HPLC",
        },
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"RES-{suffix}-25KG",
            "package_size": "25kg/纸板桶",
            "base_unit": "kg",
            "purity": "98.00",
            "extraction_method": "虎杖提取",
            "test_method": "HPLC",
        },
    ).get_json()["data"]
    return {
        "ent": ent,
        "shop1": shop1,
        "shop2": shop2,
        "wh": wh,
        "sup": sup,
        "spu": spu,
        "sku": sku,
    }


def _create_customer(client, headers, shop_id: int, name: str, monthly: bool = False, credit_limit: str = "0.00"):
    body = {
        "customer_type": 1,
        "customer_name": name,
        "license_name": f"{name}股份有限公司",
        "credit_code": "91310000MA1234567X",
        "contact_person": "赵采购",
        "phone": "13600004444",
        "owner_shop_id": shop_id,
    }
    if monthly:
        body["settlement_type"] = "MONTHLY"
        body["monthly_due_day"] = 20
        body["credit_limit"] = credit_limit
    resp = client.post("/api/v1/partners/customers", headers=headers, json=body)
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def test_sales_contract_full_lifecycle_light_approval_scan_and_order_link(
    app, client, auth_headers, tmp_path
):
    app.config["CONTRACT_UPLOAD_DIR"] = str(tmp_path / "contracts")
    m = _seed_contract_master(client, auth_headers, suffix="SLS")

    sales_headers, _sales_emp_id = _make_role_user(
        client, app, "sales", "sales_ct_1", shop_ids=[m["shop1"]["id"]]
    )
    mgr_headers, _mgr_emp_id = _make_role_user(
        client, app, "sales_manager", "mgr_ct_1", shop_ids=[m["shop1"]["id"]]
    )
    mgr2_headers, _mgr2_emp_id = _make_role_user(
        client, app, "shop_manager", "shopmgr_ct_1", shop_ids=[m["shop1"]["id"]]
    )

    cust = _create_customer(client, sales_headers, m["shop1"]["id"], "华东健康科技")
    assert cust["follow_stage"] == CustomerFollowStage.LEAD.value

    tpl_resp = client.get("/api/v1/contracts/templates", headers=sales_headers)
    assert tpl_resp.status_code == 200
    tpls = tpl_resp.get_json()["data"]
    assert len(tpls) == 3
    assert all(t["direction"] == "SALES" for t in tpls)
    spot_tpl = next(t for t in tpls if t["template_code"] == "SALES_SPOT_PREPAID")

    c_small_resp = client.post(
        "/api/v1/contracts",
        headers=sales_headers,
        json={
            "direction": "SALES",
            "contract_type": "SPOT",
            "template_id": spot_tpl["id"],
            "customer_id": cust["id"],
            "shop_id": m["shop1"]["id"],
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "1000.00"}
            ],
        },
    )
    assert c_small_resp.status_code == 201, c_small_resp.get_json()
    c_small = c_small_resp.get_json()["data"]
    assert c_small["status"] == "DRAFT"
    assert c_small["clauses_modified"] == 0
    assert c_small["total_amount"] == "10000.00"
    assert c_small["total_amount_cn"] == "壹万元整"
    assert c_small["party_a"]["name"] == "华东健康科技股份有限公司"
    assert c_small["party_b"]["name"] == m["ent"]["entity_name"]
    assert c_small["supplier_id"] is None
    assert c_small["can_edit"] is True

    sub_small = client.post(
        f"/api/v1/contracts/{c_small['id']}/submit",
        headers=sales_headers,
        json={},
    )
    assert sub_small.status_code == 200, sub_small.get_json()
    assert sub_small.get_json()["data"]["status"] == "APPROVED"

    assert (
        client.post(
            f"/api/v1/contracts/{c_small['id']}/void",
            headers=sales_headers,
            json={"reason": "测试作废"},
        ).status_code
        == 403
    )
    void_ok = client.post(
        f"/api/v1/contracts/{c_small['id']}/void",
        headers=mgr_headers,
        json={"reason": "客户改单重签"},
    )
    assert void_ok.status_code == 200
    assert void_ok.get_json()["data"]["status"] == "VOIDED"

    modified_clauses = list(spot_tpl["clauses"])
    modified_clauses[0] = {
        "title": modified_clauses[0]["title"],
        "body": "特殊条款：延长质量异议期至 30 个工作日。",
    }
    c_big_resp = client.post(
        "/api/v1/contracts",
        headers=mgr_headers,
        json={
            "direction": "SALES",
            "contract_type": "SPOT",
            "template_id": spot_tpl["id"],
            "customer_id": cust["id"],
            "shop_id": m["shop1"]["id"],
            "clauses": modified_clauses,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "60", "unit": "kg", "unit_price": "1000.00"}
            ],
        },
    )
    assert c_big_resp.status_code == 201, c_big_resp.get_json()
    c_big = c_big_resp.get_json()["data"]
    assert c_big["clauses_modified"] == 1
    assert c_big["total_amount"] == "60000.00"

    sub_big = client.post(
        f"/api/v1/contracts/{c_big['id']}/submit",
        headers=mgr_headers,
        json={},
    )
    assert sub_big.status_code == 200
    big_data = sub_big.get_json()["data"]
    assert big_data["status"] == "PENDING_REVIEW"
    assert "修改了标准模板条款" in big_data["approval_required_reasons"]
    assert "超过免审阈值" in big_data["approval_required_reasons"]
    assert big_data["can_approve"] is False

    self_app = client.post(
        f"/api/v1/contracts/{c_big['id']}/approve",
        headers=mgr_headers,
        json={"remark": "尝试自审"},
    )
    assert self_app.status_code == 403

    rej = client.post(
        f"/api/v1/contracts/{c_big['id']}/reject",
        headers=mgr2_headers,
        json={"remark": "质保期过长请改成15天"},
    )
    assert rej.status_code == 200
    assert rej.get_json()["data"]["status"] == "DRAFT"

    modified_clauses[0]["body"] = "特殊条款：质量异议期 15 个工作日。"
    upd = client.put(
        f"/api/v1/contracts/{c_big['id']}",
        headers=mgr_headers,
        json={"clauses": modified_clauses},
    )
    assert upd.status_code == 200
    assert (
        client.post(
            f"/api/v1/contracts/{c_big['id']}/submit",
            headers=mgr_headers,
            json={},
        ).get_json()["data"]["status"]
        == "PENDING_REVIEW"
    )

    detail_for_mgr2 = client.get(
        f"/api/v1/contracts/{c_big['id']}", headers=mgr2_headers
    ).get_json()["data"]
    assert detail_for_mgr2["can_approve"] is True
    app_ok = client.post(
        f"/api/v1/contracts/{c_big['id']}/approve",
        headers=mgr2_headers,
        json={"remark": "条款已核对，同意定稿"},
    )
    assert app_ok.status_code == 200
    assert app_ok.get_json()["data"]["status"] == "APPROVED"

    sent = client.post(
        f"/api/v1/contracts/{c_big['id']}/mark-sent",
        headers=mgr_headers,
        json={},
    )
    assert sent.status_code == 200
    assert sent.get_json()["data"]["status"] == "SENT"

    bad_exe = client.post(
        f"/api/v1/contracts/{c_big['id']}/signed-file",
        headers=mgr_headers,
        data={"file": (BytesIO(b"MZ\x90\x00evil"), "virus.exe")},
        content_type="multipart/form-data",
    )
    assert bad_exe.status_code == 422

    bad_pdf = client.post(
        f"/api/v1/contracts/{c_big['id']}/signed-file",
        headers=mgr_headers,
        data={"file": (BytesIO(b"NOT-A-PDF-HEADER"), "fake.pdf")},
        content_type="multipart/form-data",
    )
    assert bad_pdf.status_code == 422

    pdf_bytes = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"
    up_ok = client.post(
        f"/api/v1/contracts/{c_big['id']}/signed-file",
        headers=mgr_headers,
        data={
            "file": (BytesIO(pdf_bytes), "signed_contract.pdf"),
            "mark_signed": "true",
        },
        content_type="multipart/form-data",
    )
    assert up_ok.status_code == 200, up_ok.get_json()
    up_data = up_ok.get_json()["data"]
    assert up_data["status"] == "SIGNED"
    assert up_data["has_signed_file"] is True
    assert up_data["signed_file_name"] == "signed_contract.pdf"
    assert up_data["signed_file_mime"] == "application/pdf"

    dl = client.get(
        f"/api/v1/contracts/{c_big['id']}/signed-file",
        headers=mgr_headers,
    )
    assert dl.status_code == 200
    assert dl.mimetype == "application/pdf"
    assert dl.data == pdf_bytes

    cust_after = client.get(
        f"/api/v1/partners/customers/{cust['id']}", headers=mgr_headers
    ).get_json()["data"]
    assert cust_after["follow_stage"] == CustomerFollowStage.NEGOTIATING.value

    tl_all = client.get(
        f"/api/v1/partners/customers/{cust['id']}/timeline?event_type=ALL",
        headers=mgr_headers,
    ).get_json()["data"]
    ct_events_all = [e for e in tl_all["events"] if e["event_type"] == "CONTRACT"]
    assert any(e["contract_id"] == c_big["id"] and e["status"] == "SIGNED" for e in ct_events_all)

    tl_trade = client.get(
        f"/api/v1/partners/customers/{cust['id']}/timeline?event_type=TRADE",
        headers=mgr_headers,
    ).get_json()["data"]
    assert any(
        e["event_type"] == "CONTRACT" and e["contract_id"] == c_big["id"]
        for e in tl_trade["events"]
    )

    ord_resp = client.post(
        "/api/v1/orders",
        headers=mgr_headers,
        json={
            "shop_id": m["shop1"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "contract_id": c_big["id"],
            "paid": True,
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "30",
                    "unit": "kg",
                    "unit_price": "1000.00",
                    "manual_cost_price": "600.00",
                }
            ],
        },
    )
    assert ord_resp.status_code == 201, ord_resp.get_json()
    order = ord_resp.get_json()["data"]
    assert order["contract_id"] == c_big["id"]
    assert order["contract_no"] == c_big["contract_no"]

    ord_detail = client.get(
        f"/api/v1/orders/{order['id']}", headers=mgr_headers
    ).get_json()["data"]
    assert ord_detail["contract_id"] == c_big["id"]
    assert ord_detail["contract_no"] == c_big["contract_no"]

    c_exec = client.get(
        f"/api/v1/contracts/{c_big['id']}", headers=mgr_headers
    ).get_json()["data"]
    assert c_exec["status"] == "EXECUTING"
    assert c_exec["executed_amount"] == "30000.00"
    assert c_exec["execution_rate"] == "50.00"
    assert len(c_exec["orders"]) == 1
    assert c_exec["orders"][0]["order_no"] == order["order_no"]

    assert (
        client.post(
            f"/api/v1/contracts/{c_big['id']}/void",
            headers=auth_headers,
            json={"reason": "不能作废执行中合同"},
        ).status_code
        == 400
    )

    comp = client.post(
        f"/api/v1/contracts/{c_big['id']}/complete",
        headers=mgr_headers,
        json={"remark": "全部交付结清"},
    )
    assert comp.status_code == 200
    assert comp.get_json()["data"]["status"] == "COMPLETED"

    dup = client.post(
        f"/api/v1/contracts/{c_big['id']}/duplicate",
        headers=mgr_headers,
    )
    assert dup.status_code == 201
    dup_data = dup.get_json()["data"]
    assert dup_data["status"] == "DRAFT"
    assert dup_data["contract_no"] != c_big["contract_no"]
    assert dup_data["total_amount"] == "60000.00"
    assert len(dup_data["items"]) == 1

    cust_before_dup_sign = client.get(
        f"/api/v1/partners/customers/{cust['id']}", headers=mgr_headers
    ).get_json()["data"]
    assert cust_before_dup_sign["follow_stage"] == CustomerFollowStage.WON.value

    dup_sub = client.post(
        f"/api/v1/contracts/{dup_data['id']}/submit",
        headers=mgr_headers,
        json={},
    )
    assert dup_sub.status_code == 200
    assert dup_sub.get_json()["data"]["status"] == "PENDING_REVIEW"

    dup_app = client.post(
        f"/api/v1/contracts/{dup_data['id']}/approve",
        headers=mgr2_headers,
        json={"remark": "审批复购合同"},
    )
    assert dup_app.status_code == 200
    assert dup_app.get_json()["data"]["status"] == "APPROVED"

    dup_signed = client.post(
        f"/api/v1/contracts/{dup_data['id']}/mark-signed",
        headers=mgr_headers,
        json={},
    )
    assert dup_signed.status_code == 200
    assert dup_signed.get_json()["data"]["status"] == "SIGNED"

    cust_won = client.get(
        f"/api/v1/partners/customers/{cust['id']}", headers=mgr_headers
    ).get_json()["data"]
    assert cust_won["follow_stage"] == CustomerFollowStage.WON.value


def test_super_admin_self_approve_logged_and_monthly_credit_trigger(app, client, auth_headers):
    m = _seed_contract_master(client, auth_headers, suffix="MON")
    cust = _create_customer(
        client, auth_headers, m["shop1"]["id"], "月结授信客户", monthly=True, credit_limit="20000.00"
    )
    r_ord = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop1"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "paid": False,
            "settlement_type": "MONTHLY",
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "12",
                    "unit": "kg",
                    "unit_price": "1000.00",
                    "manual_cost_price": "500.00",
                }
            ],
        },
    )
    assert r_ord.status_code == 201, r_ord.get_json()

    c_resp = client.post(
        "/api/v1/contracts",
        headers=auth_headers,
        json={
            "direction": "SALES",
            "contract_type": "MONTHLY",
            "customer_id": cust["id"],
            "shop_id": m["shop1"]["id"],
            "settlement_type": "MONTHLY",
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "10", "unit": "kg", "unit_price": "1000.00"}
            ],
        },
    )
    assert c_resp.status_code == 201
    ct_id = c_resp.get_json()["data"]["id"]

    sub = client.post(f"/api/v1/contracts/{ct_id}/submit", headers=auth_headers, json={})
    sub_data = sub.get_json()["data"]
    assert sub_data["status"] == "PENDING_REVIEW"
    assert "采用月结结算方式" in sub_data["approval_required_reasons"]
    assert "超出授信额度" in sub_data["approval_required_reasons"]

    app_resp = client.post(
        f"/api/v1/contracts/{ct_id}/approve",
        headers=auth_headers,
        json={"remark": "超管特批"},
    )
    assert app_resp.status_code == 200
    assert app_resp.get_json()["data"]["status"] == "APPROVED"

    with app.app_context():
        log = (
            db.session.query(AuditLog)
            .filter_by(module="contract", action="approve", biz_id=str(ct_id))
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert log is not None
        assert json.loads(log.detail_json)["self_approve_override"] is True


def test_create_contract_from_source_order_and_source_purchase_and_purchase_lifecycle(
    app, client, auth_headers, tmp_path
):
    app.config["CONTRACT_UPLOAD_DIR"] = str(tmp_path / "contracts_po")
    m = _seed_contract_master(client, auth_headers, suffix="SRC")
    purchaser_headers, _ = _make_role_user(client, app, "purchaser", "pur_ct_1")
    finance_headers, _ = _make_role_user(client, app, "finance", "fin_ct_1")
    cust = _create_customer(client, auth_headers, m["shop1"]["id"], "来源单客户")

    ord_resp = client.post(
        "/api/v1/orders",
        headers=auth_headers,
        json={
            "shop_id": m["shop1"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": cust["id"],
            "consignee": "刘收货",
            "consignee_phone": "13500005555",
            "consignee_address": "上海市浦东新区张江高科技园区",
            "paid": True,
            "items": [
                {
                    "sku_id": m["sku"]["id"],
                    "quantity": "5",
                    "unit": "kg",
                    "unit_price": "1200.00",
                    "manual_cost_price": "700.00",
                }
            ],
        },
    )
    assert ord_resp.status_code == 201
    src_ord = ord_resp.get_json()["data"]

    ct_from_ord = client.post(
        "/api/v1/contracts",
        headers=auth_headers,
        json={"direction": "SALES", "source_order_id": src_ord["id"]},
    )
    assert ct_from_ord.status_code == 201, ct_from_ord.get_json()
    c_ord = ct_from_ord.get_json()["data"]
    assert c_ord["customer_id"] == cust["id"]
    assert c_ord["source_order_id"] == src_ord["id"]
    assert c_ord["source_order_no"] == src_ord["order_no"]
    assert c_ord["delivery_contact"] == "刘收货"
    assert c_ord["delivery_address"] == "上海市浦东新区张江高科技园区"
    assert c_ord["total_amount"] == "6000.00"
    assert len(c_ord["items"]) == 1

    po_resp = client.post(
        "/api/v1/purchases",
        headers=purchaser_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "20", "unit": "kg", "unit_price": "600.00"}
            ],
        },
    )
    assert po_resp.status_code == 201, po_resp.get_json()
    src_po = po_resp.get_json()["data"]

    ct_from_po = client.post(
        "/api/v1/contracts",
        headers=purchaser_headers,
        json={"direction": "PURCHASE", "source_purchase_id": src_po["id"]},
    )
    assert ct_from_po.status_code == 201, ct_from_po.get_json()
    c_src_po = ct_from_po.get_json()["data"]
    assert c_src_po["supplier_id"] == m["sup"]["id"]
    assert c_src_po["source_purchase_id"] == src_po["id"]
    assert c_src_po["source_purchase_no"] == src_po["purchase_no"]
    assert c_src_po["party_a"]["name"] == m["ent"]["entity_name"]
    assert c_src_po["party_b"]["name"] == m["sup"]["supplier_name"]
    assert c_src_po["delivery_address"] == m["wh"]["address"]
    assert c_src_po["total_amount"] == "12000.00"

    p_tpls = client.get(
        "/api/v1/contracts/templates?direction=PURCHASE", headers=purchaser_headers
    ).get_json()["data"]
    assert len(p_tpls) == 2
    assert all(t["direction"] == "PURCHASE" for t in p_tpls)

    pc_resp = client.post(
        "/api/v1/contracts",
        headers=purchaser_headers,
        json={
            "direction": "PURCHASE",
            "contract_type": "SPOT",
            "supplier_id": m["sup"]["id"],
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "100", "unit": "kg", "unit_price": "800.00"}
            ],
        },
    )
    assert pc_resp.status_code == 201, pc_resp.get_json()
    pc = pc_resp.get_json()["data"]
    assert pc["total_amount"] == "80000.00"
    assert pc["contract_no"].startswith("PC")

    pc_sub = client.post(
        f"/api/v1/contracts/{pc['id']}/submit",
        headers=purchaser_headers,
        json={},
    )
    assert pc_sub.status_code == 200
    assert pc_sub.get_json()["data"]["status"] == "PENDING_REVIEW"

    assert (
        client.post(
            f"/api/v1/contracts/{pc['id']}/approve",
            headers=purchaser_headers,
            json={},
        ).status_code
        == 403
    )

    pc_app = client.post(
        f"/api/v1/contracts/{pc['id']}/approve",
        headers=finance_headers,
        json={"remark": "财务复核单价与条款无误"},
    )
    assert pc_app.status_code == 200
    assert pc_app.get_json()["data"]["status"] == "APPROVED"

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    pc_scan = client.post(
        f"/api/v1/contracts/{pc['id']}/signed-file",
        headers=purchaser_headers,
        data={"file": (BytesIO(png_bytes), "po_signed.png"), "mark_signed": "true"},
        content_type="multipart/form-data",
    )
    assert pc_scan.status_code == 200
    assert pc_scan.get_json()["data"]["status"] == "SIGNED"

    linked_po_resp = client.post(
        "/api/v1/purchases",
        headers=purchaser_headers,
        json={
            "supplier_id": m["sup"]["id"],
            "warehouse_id": m["wh"]["id"],
            "contract_id": pc["id"],
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "50", "unit": "kg", "unit_price": "800.00"}
            ],
        },
    )
    assert linked_po_resp.status_code == 201, linked_po_resp.get_json()
    linked_po = linked_po_resp.get_json()["data"]
    assert linked_po["contract_id"] == pc["id"]
    assert linked_po["contract_no"] == pc["contract_no"]

    po_detail = client.get(
        f"/api/v1/purchases/{linked_po['id']}", headers=purchaser_headers
    ).get_json()["data"]
    assert po_detail["contract_id"] == pc["id"]
    assert po_detail["contract_no"] == pc["contract_no"]

    pc_exec = client.get(
        f"/api/v1/contracts/{pc['id']}", headers=purchaser_headers
    ).get_json()["data"]
    assert pc_exec["status"] == "EXECUTING"
    assert pc_exec["executed_amount"] == "40000.00"
    assert pc_exec["execution_rate"] == "50.00"
    assert len(pc_exec["purchase_orders"]) == 1
    assert pc_exec["purchase_orders"][0]["purchase_no"] == linked_po["purchase_no"]

    lst = client.get(
        "/api/v1/contracts?direction=PURCHASE", headers=purchaser_headers
    ).get_json()["data"]
    assert lst["summary"]["total"] == 2
    assert lst["summary"]["executing"] == 1
    assert lst["summary"]["draft"] == 1


def test_strict_rbac_isolation_sales_vs_purchase_and_data_scope(
    app, client, auth_headers, tmp_path
):
    app.config["CONTRACT_UPLOAD_DIR"] = str(tmp_path / "contracts_rbac")
    m = _seed_contract_master(client, auth_headers, suffix="RBAC")

    sales_a_headers, sales_a_emp = _make_role_user(
        client, app, "sales", "sales_rbac_a", shop_ids=[m["shop1"]["id"]]
    )
    sales_b_headers, _sales_b_emp = _make_role_user(
        client, app, "sales", "sales_rbac_b", shop_ids=[m["shop1"]["id"]]
    )
    shop1_mgr_headers, _ = _make_role_user(
        client, app, "shop_manager", "shopmgr_rbac_1", shop_ids=[m["shop1"]["id"]]
    )
    shop2_mgr_headers, _ = _make_role_user(
        client, app, "shop_manager", "shopmgr_rbac_2", shop_ids=[m["shop2"]["id"]]
    )
    sales_mgr_headers, _ = _make_role_user(
        client, app, "sales_manager", "salesmgr_rbac", shop_ids=[m["shop1"]["id"]]
    )
    purchaser_headers, _ = _make_role_user(client, app, "purchaser", "purchaser_rbac")

    cust_a = _create_customer(client, sales_a_headers, m["shop1"]["id"], "销售A客户")

    sc_resp = client.post(
        "/api/v1/contracts",
        headers=sales_a_headers,
        json={
            "direction": "SALES",
            "contract_type": "SPOT",
            "customer_id": cust_a["id"],
            "shop_id": m["shop1"]["id"],
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "5", "unit": "kg", "unit_price": "500.00"}
            ],
        },
    )
    assert sc_resp.status_code == 201
    sc_id = sc_resp.get_json()["data"]["id"]
    client.post(f"/api/v1/contracts/{sc_id}/submit", headers=sales_a_headers, json={})
    client.post(
        f"/api/v1/contracts/{sc_id}/signed-file",
        headers=sales_a_headers,
        data={"file": (BytesIO(b"%PDF-1.4\nsales"), "sales.pdf")},
        content_type="multipart/form-data",
    )

    pc_resp = client.post(
        "/api/v1/contracts",
        headers=purchaser_headers,
        json={
            "direction": "PURCHASE",
            "contract_type": "SPOT",
            "supplier_id": m["sup"]["id"],
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": "5", "unit": "kg", "unit_price": "300.00"}
            ],
        },
    )
    assert pc_resp.status_code == 201
    pc_id = pc_resp.get_json()["data"]["id"]
    client.post(f"/api/v1/contracts/{pc_id}/submit", headers=purchaser_headers, json={})
    client.post(
        f"/api/v1/contracts/{pc_id}/signed-file",
        headers=purchaser_headers,
        data={"file": (BytesIO(b"%PDF-1.4\npurchase"), "purchase.pdf")},
        content_type="multipart/form-data",
    )

    for role_name, hdrs in (
        ("sales", sales_a_headers),
        ("shop_manager", shop1_mgr_headers),
        ("sales_manager", sales_mgr_headers),
    ):
        assert client.get("/api/v1/contracts?direction=PURCHASE", headers=hdrs).status_code == 403, role_name
        assert client.get("/api/v1/contracts/templates?direction=PURCHASE", headers=hdrs).status_code == 403, role_name
        assert (
            client.post(
                "/api/v1/contracts",
                headers=hdrs,
                json={
                    "direction": "PURCHASE",
                    "supplier_id": m["sup"]["id"],
                    "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit_price": "100"}],
                },
            ).status_code
            == 403
        ), role_name
        assert client.get(f"/api/v1/contracts/{pc_id}", headers=hdrs).status_code == 403, role_name
        assert (
            client.post(
                f"/api/v1/contracts/{pc_id}/signed-file",
                headers=hdrs,
                data={"file": (BytesIO(b"%PDF-1.4\nhack"), "hack.pdf")},
                content_type="multipart/form-data",
            ).status_code
            == 403
        ), role_name
        assert client.get(f"/api/v1/contracts/{pc_id}/signed-file", headers=hdrs).status_code == 403, role_name
        unfiltered = client.get("/api/v1/contracts", headers=hdrs)
        assert unfiltered.status_code == 200
        assert all(row["direction"] == "SALES" for row in unfiltered.get_json()["data"]["items"])

    assert client.get("/api/v1/contracts?direction=SALES", headers=purchaser_headers).status_code == 403
    assert client.get("/api/v1/contracts/templates?direction=SALES", headers=purchaser_headers).status_code == 403
    assert (
        client.post(
            "/api/v1/contracts",
            headers=purchaser_headers,
            json={
                "direction": "SALES",
                "customer_id": cust_a["id"],
                "items": [{"sku_id": m["sku"]["id"], "quantity": "1", "unit_price": "100"}],
            },
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/contracts/{sc_id}", headers=purchaser_headers).status_code == 403
    assert client.get(f"/api/v1/contracts/{sc_id}/signed-file", headers=purchaser_headers).status_code == 403

    assert client.get(f"/api/v1/contracts/{sc_id}", headers=sales_b_headers).status_code == 403
    assert client.get(f"/api/v1/contracts/{sc_id}/signed-file", headers=sales_b_headers).status_code == 403
    list_b = client.get("/api/v1/contracts", headers=sales_b_headers).get_json()["data"]
    assert list_b["items"] == []
    assert list_b["summary"]["total"] == 0

    assert client.get(f"/api/v1/contracts/{sc_id}", headers=shop2_mgr_headers).status_code == 403
    assert client.get(f"/api/v1/contracts/{sc_id}/signed-file", headers=shop2_mgr_headers).status_code == 403
    assert client.get(f"/api/v1/contracts/{sc_id}", headers=shop1_mgr_headers).status_code == 200
    assert sales_a_emp > 0


def test_contract_db_check_constraints_enforced(app):
    with app.app_context():
        with pytest.raises(IntegrityError):
            db.session.add(
                Contract(
                    contract_no="SC-BAD-001",
                    direction="SALES",
                    contract_type="SPOT",
                    title="非法方向合同",
                    customer_id=1,
                    supplier_id=2,
                )
            )
            db.session.flush()
        db.session.rollback()

        with pytest.raises(IntegrityError):
            db.session.add(
                Contract(
                    contract_no="PC-BAD-002",
                    direction="PURCHASE",
                    contract_type="SPOT",
                    title="缺供应商采购合同",
                    customer_id=None,
                    supplier_id=None,
                )
            )
            db.session.flush()
        db.session.rollback()

        ct = Contract(
            contract_no="SC-OK-003",
            direction="SALES",
            contract_type="SPOT",
            title="正常主表",
            customer_id=1,
        )
        db.session.add(ct)
        db.session.flush()
        with pytest.raises(IntegrityError):
            db.session.add(
                ContractItem(
                    contract_id=ct.id,
                    sort_order=1,
                    product_name="白藜芦醇",
                    unit="kg",
                    quantity=Decimal("0.0000"),
                    unit_price=Decimal("100.0000"),
                    line_amount=Decimal("0.00"),
                )
            )
            db.session.flush()
        db.session.rollback()


def test_template_crud_rbac_and_draft_void_and_direct_mark_signed(app, client, auth_headers):
    m = _seed_contract_master(client, auth_headers, suffix="TPL")
    sales_headers, _ = _make_role_user(
        client, app, "sales", "sales_tpl_u", shop_ids=[m["shop1"]["id"]]
    )
    sales_mgr_headers, _ = _make_role_user(
        client, app, "sales_manager", "smgr_tpl_u", shop_ids=[m["shop1"]["id"]]
    )
    purchaser_headers, _ = _make_role_user(client, app, "purchaser", "pur_tpl_u")
    finance_headers, _ = _make_role_user(client, app, "finance", "fin_tpl_u")

    tpl_payload = {
        "template_code": "SALES_CUSTOM_01",
        "template_name": "大客户专属销售模板",
        "direction": "SALES",
        "contract_type": "SPOT",
        "title_text": "大客户植提购销合同",
        "default_tax_mode": "TAX_INCLUDED_13",
        "clauses": [{"title": "一、品质", "body": "随货附带COA报告。"}],
    }
    assert client.post("/api/v1/contracts/templates", headers=sales_headers, json=tpl_payload).status_code == 403
    assert client.post("/api/v1/contracts/templates", headers=purchaser_headers, json=tpl_payload).status_code == 403
    assert client.post("/api/v1/contracts/templates", headers=finance_headers, json=tpl_payload).status_code == 403

    created_tpl = client.post("/api/v1/contracts/templates", headers=sales_mgr_headers, json=tpl_payload)
    assert created_tpl.status_code == 201, created_tpl.get_json()
    tpl_id = created_tpl.get_json()["data"]["id"]

    upd_tpl = client.put(
        f"/api/v1/contracts/templates/{tpl_id}",
        headers=sales_mgr_headers,
        json={"template_name": "大客户专属销售模板V2"},
    )
    assert upd_tpl.status_code == 200
    assert upd_tpl.get_json()["data"]["template_name"] == "大客户专属销售模板V2"

    p_tpl_payload = {
        "template_code": "PURCHASE_CUSTOM_01",
        "template_name": "核心原料采购模板",
        "direction": "PURCHASE",
        "contract_type": "SPOT",
        "title_text": "核心原料采购合同",
        "default_tax_mode": "TAX_INCLUDED_13",
        "clauses": [{"title": "一、验货", "body": "入库抽检合格后结算。"}],
    }
    assert client.post("/api/v1/contracts/templates", headers=sales_mgr_headers, json=p_tpl_payload).status_code == 403
    assert client.post("/api/v1/contracts/templates", headers=purchaser_headers, json=p_tpl_payload).status_code == 403
    p_tpl_ok = client.post("/api/v1/contracts/templates", headers=finance_headers, json=p_tpl_payload)
    assert p_tpl_ok.status_code == 201, p_tpl_ok.get_json()

    cust = _create_customer(client, sales_headers, m["shop1"]["id"], "模板客户")
    c_draft = client.post(
        "/api/v1/contracts",
        headers=sales_headers,
        json={
            "direction": "SALES",
            "contract_type": "SPOT",
            "template_id": tpl_id,
            "customer_id": cust["id"],
            "shop_id": m["shop1"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit_price": "500.00"}],
        },
    ).get_json()["data"]
    void_draft = client.post(
        f"/api/v1/contracts/{c_draft['id']}/void",
        headers=sales_headers,
        json={"reason": "草稿作废重做"},
    )
    assert void_draft.status_code == 200
    assert void_draft.get_json()["data"]["status"] == "VOIDED"

    c_sign = client.post(
        "/api/v1/contracts",
        headers=sales_headers,
        json={
            "direction": "SALES",
            "contract_type": "SPOT",
            "template_id": tpl_id,
            "customer_id": cust["id"],
            "shop_id": m["shop1"]["id"],
            "items": [{"sku_id": m["sku"]["id"], "quantity": "2", "unit_price": "500.00"}],
        },
    ).get_json()["data"]
    assert client.post(f"/api/v1/contracts/{c_sign['id']}/submit", headers=sales_headers, json={}).get_json()["data"]["status"] == "APPROVED"
    ms = client.post(
        f"/api/v1/contracts/{c_sign['id']}/mark-signed",
        headers=sales_headers,
        json={"sign_date": "2026-12-31"},
    )
    assert ms.status_code == 200
    assert ms.get_json()["data"]["status"] == "SIGNED"
    assert ms.get_json()["data"]["sign_date"] == "2026-12-31"

