"""Regression tests for the two bugs uncovered by formal verification (INV-5 & FEFO-7C)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO, InventoryRefType
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.services.inventory_service import InventoryService


def _seed_basic(client, auth_headers: dict[str, str], suffix: str) -> dict:
    ent = client.post(
        "/api/v1/org/entities", headers=auth_headers, json={"entity_name": f"FV修复主体-{suffix}"}
    ).get_json()["data"]
    shop = client.post(
        "/api/v1/org/shops",
        headers=auth_headers,
        json={"entity_id": ent["id"], "shop_name": f"FV修复店铺-{suffix}", "platform": "OFFLINE"},
    ).get_json()["data"]
    wh = client.post(
        "/api/v1/org/warehouses",
        headers=auth_headers,
        json={"warehouse_code": f"FVR-{suffix}", "warehouse_name": f"FV修复仓-{suffix}"},
    ).get_json()["data"]
    sup = client.post(
        "/api/v1/partners/suppliers",
        headers=auth_headers,
        json={"supplier_code": f"SUP-FVR-{suffix}", "supplier_name": f"FV修复供应商-{suffix}"},
    ).get_json()["data"]
    cust = client.post(
        "/api/v1/partners/customers",
        headers=auth_headers,
        json={"customer_type": 2, "customer_name": f"FV修复客户-{suffix}"},
    ).get_json()["data"]
    spu = client.post(
        "/api/v1/products/spus", headers=auth_headers, json={"product_name": f"FV修复原料-{suffix}"}
    ).get_json()["data"]
    sku = client.post(
        "/api/v1/products/skus",
        headers=auth_headers,
        json={
            "product_id": spu["id"],
            "sku_code": f"FVR-{suffix}-01",
            "package_size": "1kg/袋",
            "base_unit": "kg",
            "aux_unit": "袋",
            "unit_conversion": "1.0000",
        },
    ).get_json()["data"]
    return {"ent": ent, "shop": shop, "wh": wh, "sup": sup, "cust": cust, "spu": spu, "sku": sku}


def test_inv5_expired_sample_cancel_reversal_is_idempotent(app, client, auth_headers):
    """INV-5: 跨效期取消打样回库至 -EXPIRED 隔离批次后，重复调用 reverse_sample_outbound 必须幂等返回 0。"""
    base_day = date(2026, 6, 1)
    b1_exp = base_day + timedelta(days=5)
    b2_exp = base_day + timedelta(days=30)
    after_b1 = base_day + timedelta(days=10)
    clock = {"day": base_day}

    with (
        patch("app.services.inventory_service.today_business", side_effect=lambda: clock["day"]),
        patch("app.repositories.inventory_repo.today_business", side_effect=lambda: clock["day"]),
    ):
        m = _seed_basic(client, auth_headers, "INV5")
        b1 = client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": m["wh"]["id"],
                "sku_id": m["sku"]["id"],
                "inbound_type": "CG",
                "supplier_id": m["sup"]["id"],
                "batch_no": "LOT-SMP-EXP",
                "qty": "3",
                "purchase_price": "10.00",
                "expire_date": b1_exp.isoformat(),
            },
        ).get_json()["data"]
        b2 = client.post(
            "/api/v1/inventory/inbound",
            headers=auth_headers,
            json={
                "warehouse_id": m["wh"]["id"],
                "sku_id": m["sku"]["id"],
                "inbound_type": "CG",
                "supplier_id": m["sup"]["id"],
                "batch_no": "LOT-SMP-OK",
                "qty": "3",
                "purchase_price": "12.00",
                "expire_date": b2_exp.isoformat(),
            },
        ).get_json()["data"]

        svc = InventoryService()
        sample_id = 77701
        # Sample deducts 1kg from B1 (will expire) and 2kg from B2 (stays valid)
        svc.deduct_specific_batch(
            warehouse_id=m["wh"]["id"],
            batch_id=b1["id"],
            sku_id=m["sku"]["id"],
            qty=Decimal("1"),
            ref_type=InventoryRefType.SAMPLE.value,
            ref_id=sample_id,
            commit=True,
        )
        svc.deduct_specific_batch(
            warehouse_id=m["wh"]["id"],
            batch_id=b2["id"],
            sku_id=m["sku"]["id"],
            qty=Decimal("2"),
            ref_type=InventoryRefType.SAMPLE.value,
            ref_id=sample_id,
            commit=True,
        )

        # Advance business date past B1's expiry, then call reverse_sample_outbound twice
        clock["day"] = after_b1
        first = svc.reverse_sample_outbound(sample_id=sample_id, commit=True)
        second = svc.reverse_sample_outbound(sample_id=sample_id, commit=True)
        assert first == Decimal("3.0000")
        assert second == Decimal("0.0000")

        # B1-EXPIRED must hold exactly 1kg locked (0 available), B2 restored to 3kg available
        q_exp = db.session.scalars(
            select(InventoryBatch).where(
                InventoryBatch.warehouse_id == m["wh"]["id"],
                InventoryBatch.sku_id == m["sku"]["id"],
                InventoryBatch.batch_no == "LOT-SMP-EXP-EXPIRED",
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        assert q_exp is not None
        assert Decimal(q_exp.stock_qty) == Decimal("1.0000")
        assert Decimal(q_exp.available_qty) == Decimal("0.0000")
        assert Decimal(q_exp.locked_qty) == Decimal("1.0000")

        b2_row = db.session.get(InventoryBatch, b2["id"])
        assert Decimal(b2_row.stock_qty) == Decimal("3.0000")
        assert Decimal(b2_row.available_qty) == Decimal("3.0000")


def test_fefo7c_reject_refund_only_reopens_delivered_order_for_remaining_shipment(client, auth_headers):
    """FEFO-7C: 仅退款单被驳回后，原本因该仅退款推进为 DELIVERED 的订单回退至 PARTIAL_DELIVERED 并可续发尾量。"""
    m = _seed_basic(client, auth_headers, "FEFO7C")
    client.post(
        "/api/v1/inventory/inbound",
        headers=auth_headers,
        json={
            "warehouse_id": m["wh"]["id"],
            "sku_id": m["sku"]["id"],
            "inbound_type": "CG",
            "supplier_id": m["sup"]["id"],
            "qty": "10",
            "purchase_price": "20.00",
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
            "items": [{"sku_id": m["sku"]["id"], "quantity": "3", "unit": "kg", "unit_price": "100.00"}],
        },
    ).get_json()["data"]
    oi_id = order["items"][0]["id"]

    # 1. Request REFUND_ONLY for 1 kg (status APPLY)
    ret = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"order_item_id": oi_id, "return_qty": "1", "return_type": 2}],
        },
    ).get_json()["data"]

    # 2. Ship remaining 2 kg -> order transitions to DELIVERED (2 + 1 == 3)
    ship1 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": oi_id, "quantity": "2", "unit": "kg"}],
        },
    )
    assert ship1.status_code == 201, ship1.get_json()
    assert ship1.get_json()["data"]["order_status"] == "DELIVERED"

    # 3. Reject the REFUND_ONLY return -> order MUST reopen to PARTIAL_DELIVERED
    rej = client.patch(
        f"/api/v1/fulfillment/returns/{ret['id']}/status",
        headers=auth_headers,
        json={"status": "REJECTED"},
    )
    assert rej.status_code == 200, rej.get_json()
    ord_after_rej = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert ord_after_rej["order_status"] == "PARTIAL_DELIVERED"

    # 4. Ship remaining 1 kg -> succeeds and cleanly transitions back to DELIVERED
    ship2 = client.post(
        "/api/v1/fulfillment/deliveries",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "delivery_type": "SELF",
            "logistics_company": "顺丰速运",
            "shipping_cost": "0.00",
            "items": [{"order_item_id": oi_id, "quantity": "1", "unit": "kg"}],
        },
    )
    assert ship2.status_code == 201, ship2.get_json()
    assert ship2.get_json()["data"]["order_status"] == "DELIVERED"

    # 5. Post-shipment REFUND_ONLY on a fully shipped (3/3) order stays DELIVERED when rejected
    ret_post = client.post(
        "/api/v1/fulfillment/returns",
        headers=auth_headers,
        json={
            "order_id": order["id"],
            "warehouse_id": m["wh"]["id"],
            "items": [{"order_item_id": oi_id, "return_qty": "1", "return_type": 2}],
        },
    ).get_json()["data"]
    rej_post = client.patch(
        f"/api/v1/fulfillment/returns/{ret_post['id']}/status",
        headers=auth_headers,
        json={"status": "REJECTED"},
    )
    assert rej_post.status_code == 200
    ord_final = client.get(f"/api/v1/orders/{order['id']}", headers=auth_headers).get_json()["data"]
    assert ord_final["order_status"] == "DELIVERED"
