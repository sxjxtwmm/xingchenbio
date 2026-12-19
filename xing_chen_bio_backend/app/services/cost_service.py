"""Real-time SKU cost resolver for sales-rep transparent cost & markup quoting.

No separate sales price list is maintained: cost is dynamically derived from live
inventory batches / valid supplier quotes / latest purchase price, and ONLY frozen
as an immutable snapshot on `order_item` when an order is created.

Catalog listing uses batched IN-queries (constant 4 SQL queries total, zero N+1).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.core.constants import DELETED_AT_ZERO, GLOBAL_COMPANY_ID, PurchaseStatus
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.models.partner import SupplierQuote
from app.models.product import Product, ProductSku
from app.models.purchase import PurchaseOrder, PurchaseOrderItem
from app.utils.date_util import today_business


@dataclass(frozen=True)
class CostSnapshot:
    """Point-in-time resolved cost price for a SKU."""

    sku_id: int
    cost_price: Decimal
    cost_source: str  # BATCH / QUOTE / PURCHASE / NONE
    available_qty: Decimal


def resolve_sku_costs_batch(
    *,
    company_id: int,
    sku_ids: list[int],
    warehouse_id: int | None = None,
) -> dict[int, CostSnapshot]:
    """Batch-resolve live cost snapshots for multiple SKUs in at most 3 SQL queries."""
    if not sku_ids:
        return {}

    unique_ids = list(dict.fromkeys(sku_ids))
    today = today_business()
    resolved: dict[int, CostSnapshot] = {}

    # 1. Weighted-average cost from non-expired available inventory batches (1 SQL)
    batch_filters = [
        InventoryBatch.company_id == company_id,
        InventoryBatch.sku_id.in_(unique_ids),
        InventoryBatch.deleted_at == DELETED_AT_ZERO,
        InventoryBatch.available_qty > 0,
        (InventoryBatch.expire_date.is_(None)) | (InventoryBatch.expire_date >= today),
    ]
    if warehouse_id is not None:
        batch_filters.append(InventoryBatch.warehouse_id == warehouse_id)

    batch_rows = db.session.execute(
        select(
            InventoryBatch.sku_id,
            func.coalesce(func.sum(InventoryBatch.available_qty), Decimal("0.0000")).label("qty"),
            func.coalesce(
                func.sum(InventoryBatch.available_qty * InventoryBatch.purchase_price),
                Decimal("0.0000"),
            ).label("val"),
        )
        .where(*batch_filters)
        .group_by(InventoryBatch.sku_id)
    ).mappings().all()

    for row in batch_rows:
        qty = Decimal(row["qty"] or Decimal("0.0000"))
        if qty > 0:
            avg_cost = (Decimal(row["val"]) / qty).quantize(Decimal("0.0001"))
            sid = int(row["sku_id"])
            resolved[sid] = CostSnapshot(
                sku_id=sid,
                cost_price=avg_cost,
                cost_source="BATCH",
                available_qty=qty,
            )

    remaining = [sid for sid in unique_ids if sid not in resolved]
    if remaining:
        # 2. Latest active supplier quote per remaining SKU (1 SQL)
        quote_rows = db.session.execute(
            select(SupplierQuote.sku_id, SupplierQuote.quote_price)
            .where(
                SupplierQuote.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
                SupplierQuote.sku_id.in_(remaining),
                SupplierQuote.status == 1,
                SupplierQuote.deleted_at == DELETED_AT_ZERO,
                SupplierQuote.valid_start_date <= today,
                (SupplierQuote.valid_end_date.is_(None))
                | (SupplierQuote.valid_end_date >= today),
            )
            .order_by(
                SupplierQuote.sku_id.asc(),
                SupplierQuote.quote_date.desc(),
                SupplierQuote.id.desc(),
            )
        ).all()
        for sid_raw, q_price in quote_rows:
            sid = int(sid_raw)
            if sid not in resolved:
                resolved[sid] = CostSnapshot(
                    sku_id=sid,
                    cost_price=Decimal(q_price).quantize(Decimal("0.0001")),
                    cost_source="QUOTE",
                    available_qty=Decimal("0.0000"),
                )

    remaining = [sid for sid in unique_ids if sid not in resolved]
    if remaining:
        # 3. Latest historical purchase price per remaining SKU (excluding cancelled POs)
        po_rows = db.session.execute(
            select(PurchaseOrderItem.sku_id, PurchaseOrderItem.unit_price)
            .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderItem.purchase_id)
            .where(
                PurchaseOrderItem.company_id == company_id,
                PurchaseOrderItem.sku_id.in_(remaining),
                PurchaseOrderItem.deleted_at == DELETED_AT_ZERO,
                PurchaseOrder.company_id == company_id,
                PurchaseOrder.deleted_at == DELETED_AT_ZERO,
                PurchaseOrder.status != PurchaseStatus.CANCELLED.value,
            )
            .order_by(PurchaseOrderItem.sku_id.asc(), PurchaseOrderItem.id.desc())
        ).all()
        for sid_raw, u_price in po_rows:
            sid = int(sid_raw)
            if sid not in resolved:
                resolved[sid] = CostSnapshot(
                    sku_id=sid,
                    cost_price=Decimal(u_price).quantize(Decimal("0.0001")),
                    cost_source="PURCHASE",
                    available_qty=Decimal("0.0000"),
                )

    for sid in unique_ids:
        if sid not in resolved:
            resolved[sid] = CostSnapshot(
                sku_id=sid,
                cost_price=Decimal("0.0000"),
                cost_source="NONE",
                available_qty=Decimal("0.0000"),
            )
    return resolved


def resolve_sku_current_cost(
    *,
    company_id: int,
    sku_id: int,
    warehouse_id: int | None = None,
) -> CostSnapshot:
    """Resolve live reference cost price for a single SKU."""
    return resolve_sku_costs_batch(
        company_id=company_id,
        sku_ids=[sku_id],
        warehouse_id=warehouse_id,
    )[sku_id]


def list_sku_cost_catalog(
    *,
    company_id: int,
    keyword: str | None = None,
    warehouse_id: int | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """Return active SKUs with live reference cost price and available stock (4 SQL max)."""
    stmt = (
        select(ProductSku, Product)
        .join(Product, Product.id == ProductSku.product_id)
        .where(
            ProductSku.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
            ProductSku.deleted_at == DELETED_AT_ZERO,
            ProductSku.status == 1,
            Product.company_id.in_([GLOBAL_COMPANY_ID, company_id]),
            Product.deleted_at == DELETED_AT_ZERO,
        )
        .order_by(ProductSku.id.desc())
        .limit(limit)
    )
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(
            ProductSku.sku_code.ilike(like)
            | ProductSku.cas_no.ilike(like)
            | Product.product_name.ilike(like)
            | Product.product_alias.ilike(like)
        )

    rows = db.session.execute(stmt).all()
    sku_ids = [sku.id for sku, _ in rows]
    cost_map = resolve_sku_costs_batch(
        company_id=company_id,
        sku_ids=sku_ids,
        warehouse_id=warehouse_id,
    )

    catalog: list[dict[str, Any]] = []
    for sku, spu in rows:
        snap = cost_map[sku.id]
        catalog.append(
            {
                "sku_id": sku.id,
                "sku_code": sku.sku_code,
                "product_id": spu.id,
                "product_name": spu.product_name,
                "product_alias": spu.product_alias,
                "category": spu.category or "",
                "cas_no": sku.cas_no or "",
                "mesh_size": sku.mesh_size or "",
                "product_color": sku.product_color or "",
                "extraction_method": sku.extraction_method or "",
                "grade": sku.grade or "",
                "test_method": sku.test_method or "",
                "package_size": sku.package_size,
                "base_unit": sku.base_unit,
                "purity": sku.purity,
                "cost_price": snap.cost_price,
                "cost_source": snap.cost_source,
                "available_qty": snap.available_qty,
            }
        )
    return catalog
