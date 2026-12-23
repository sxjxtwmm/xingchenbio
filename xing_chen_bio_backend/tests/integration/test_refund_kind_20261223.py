"""P3-7 退款性质 refund_kind（2026-12-23）。

- 无退货单直接退款：显式 COMPENSATION 优先；不传默认 OTHER。
- 退款列表支持按 refund_kind 筛选，to_dict 始终返回该字段。
- 未显式指定时，按关联退货明细类型推断：实物退货 RETURN_GOODS / 仅退款 REFUND_ONLY_QTY。

本期可发数量仍由退货/仅退款单明细数量驱动；本测试只锁定分类与推断口径。
"""

from __future__ import annotations

from decimal import Decimal

from app.extensions import db
from app.models.fulfillment import SalesReturnItem, SalesReturnNote
from app.services.finance_service import FinanceService


def _seed_basic(client, headers, suffix: str):
    ent = client.post(
        "/api/v1/org/entities", headers=headers, json={"entity_name": f"退款主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=headers,
        json={"entity_id": ent["id"], "shop_name": f"退款店-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=headers,
        json={"warehouse_code": f"WH-RK-{suffix}", "warehouse_name": f"退款仓-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=headers, json={"product_name": f"退款原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"RK-{suffix}-KG",
            "package_size": "25kg/桶",
            "base_unit": "kg",
            "aux_unit": "桶",
            "unit_conversion": "25.0000",
        },
    ).get_json()["data"]
    customer = client.post(
        "/api/v1/partners/customers",
        headers=headers,
        json={
            "customer_type": 2,
            "customer_name": f"退款客户-{suffix}",
            "license_name": f"退款客户-{suffix}有限公司",
            "credit_code": f"91310000RK{suffix.ljust(6, '0')}",
            "settlement_type": "PREPAID",
        },
    ).get_json()["data"]
    return {"shop": shop, "wh": wh, "sku": sku, "customer": customer}


def _paid_order(client, headers, m, *, qty="5", price="100.00", idem="rk-order"):
    resp = client.post(
        "/api/v1/orders",
        headers=headers,
        json={
            "shop_id": m["shop"]["id"],
            "order_channel": "OFFLINE",
            "customer_id": m["customer"]["id"],
            "paid": True,
            "idempotency_key": idem,
            "items": [
                {"sku_id": m["sku"]["id"], "quantity": qty, "unit": "kg", "unit_price": price}
            ],
        },
    )
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["data"]


def test_direct_refund_explicit_and_default_kind(client, auth_headers):
    m = _seed_basic(client, auth_headers, "A")
    order = _paid_order(client, auth_headers, m, idem="rk-a-order")

    # 显式赔偿退款
    r_comp = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "refund_amount": "50.00",
            "refund_kind": "COMPENSATION",
            "remark": "客诉赔偿",
        },
    )
    assert r_comp.status_code == 201, r_comp.get_json()
    assert r_comp.get_json()["data"]["refund_kind"] == "COMPENSATION"

    # 不传类型、无退货单 -> OTHER
    r_other = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "30.00"},
    )
    assert r_other.status_code == 201, r_other.get_json()
    assert r_other.get_json()["data"]["refund_kind"] == "OTHER"

    # 非法枚举被 422 拦截
    bad = client.post(
        "/api/v1/orders/refunds",
        headers=auth_headers,
        json={"order_id": order["id"], "refund_amount": "10.00", "refund_kind": "NOT_A_KIND"},
    )
    assert bad.status_code == 422

    # 列表筛选 COMPENSATION
    lst = client.get(
        "/api/v1/orders/refunds?refund_kind=COMPENSATION", headers=auth_headers
    ).get_json()["data"]
    items = lst["items"] if isinstance(lst, dict) and "items" in lst else lst
    assert items, "应至少有一条赔偿退款"
    assert all(it["refund_kind"] == "COMPENSATION" for it in items)
    assert any(Decimal(it["refund_amount"]) == Decimal("50.00") for it in items)


def test_infer_kind_from_return_items(app, client, auth_headers):
    m = _seed_basic(client, auth_headers, "B")
    order = _paid_order(client, auth_headers, m, idem="rk-b-order")
    order_item_id = order["items"][0]["id"]
    svc = FinanceService()

    with app.app_context():
        # 仅退款（退数量、货不退回）
        note_qty = SalesReturnNote(
            return_no="RN-RK-QTY",
            warehouse_id=m["wh"]["id"],
            shop_id=m["shop"]["id"],
            order_id=order["id"],
            customer_id=m["customer"]["id"],
            status="APPLY",
        )
        db.session.add(note_qty)
        db.session.flush()
        db.session.add(
            SalesReturnItem(
                warehouse_id=m["wh"]["id"],
                return_id=note_qty.id,
                order_item_id=order_item_id,
                batch_id=None,
                return_qty=Decimal("1"),
                actual_qty=Decimal("0"),
                return_type=2,
                quality_status=1,
            )
        )

        # 实物退货退款
        note_goods = SalesReturnNote(
            return_no="RN-RK-GOODS",
            warehouse_id=m["wh"]["id"],
            shop_id=m["shop"]["id"],
            order_id=order["id"],
            customer_id=m["customer"]["id"],
            status="APPLY",
        )
        db.session.add(note_goods)
        db.session.flush()
        db.session.add(
            SalesReturnItem(
                warehouse_id=m["wh"]["id"],
                return_id=note_goods.id,
                order_item_id=order_item_id,
                batch_id=None,
                return_qty=Decimal("2"),
                actual_qty=Decimal("2"),
                return_type=1,
                quality_status=1,
            )
        )
        db.session.commit()

        assert svc._infer_refund_kind(return_id=note_qty.id) == "REFUND_ONLY_QTY"
        assert svc._infer_refund_kind(return_id=note_goods.id) == "RETURN_GOODS"
        assert svc._infer_refund_kind(return_id=None) == "OTHER"
