"""Inventory repository aligned with `inventory_batch` (FEFO row-lock & expiry alerts)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import asc, case, func, select

from app.core.constants import DELETED_AT_ZERO
from app.extensions import db
from app.models.inventory import InventoryBatch
from app.repositories.base import BaseRepository
from app.utils.date_util import today_business


class InventoryRepository(BaseRepository[InventoryBatch]):
    """Specialized queries over `inventory_batch` using `idx_batch_fefo`."""

    def __init__(self) -> None:
        super().__init__(InventoryBatch)

    def get_batch_by_key(
        self,
        *,
        warehouse_id: int,
        sku_id: int,
        batch_no: str,
        for_update: bool = False,
    ) -> InventoryBatch | None:
        stmt = self.base_query().where(
            InventoryBatch.warehouse_id == warehouse_id,
            InventoryBatch.sku_id == sku_id,
            InventoryBatch.batch_no == batch_no,
        )
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return db.session.scalars(stmt).first()

    def list_fefo_candidates(
        self,
        *,
        warehouse_id: int,
        sku_id: int,
        for_update: bool = True,
        today: date | None = None,
    ) -> list[InventoryBatch]:
        """Fetch non-expired, non-quarantine batches with available_qty > 0 ordered by earliest expire_date."""
        ref_date = today or today_business()
        upper_batch_no = func.upper(func.trim(func.coalesce(InventoryBatch.batch_no, "")))
        base_filters = (
            InventoryBatch.deleted_at == DELETED_AT_ZERO,
            InventoryBatch.warehouse_id == warehouse_id,
            InventoryBatch.sku_id == sku_id,
            InventoryBatch.available_qty > 0,
            (InventoryBatch.expire_date.is_(None)) | (InventoryBatch.expire_date >= ref_date),
            upper_batch_no.not_like("%-DEFECT"),
            upper_batch_no.not_like("%-EXPIRED"),
        )
        if for_update:
            candidate_ids = sorted(
                int(bid)
                for bid in db.session.scalars(
                    select(InventoryBatch.id).where(*base_filters)
                ).all()
            )
            if not candidate_ids:
                return []
            locked_stmt = (
                select(InventoryBatch)
                .where(InventoryBatch.id.in_(candidate_ids))
                .order_by(asc(InventoryBatch.id))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            rows = [
                b
                for b in db.session.scalars(locked_stmt).all()
                if b.deleted_at == DELETED_AT_ZERO
                and b.available_qty > 0
                and (b.expire_date is None or b.expire_date >= ref_date)
                and not str(b.batch_no or "").strip().upper().endswith(("-DEFECT", "-EXPIRED"))
            ]
            rows.sort(
                key=lambda b: (b.expire_date is None, b.expire_date or date.max, b.id)
            )
            return rows

        null_last = case((InventoryBatch.expire_date.is_(None), 1), else_=0)
        stmt = (
            self.base_query()
            .where(*base_filters[1:])
            .order_by(asc(null_last), asc(InventoryBatch.expire_date), asc(InventoryBatch.id))
        )
        return list(db.session.scalars(stmt).all())

    def list_near_expiry_batches(
        self,
        *,
        warning_days: int = 90,
        warehouse_id: int | None = None,
        ref_date: date | None = None,
    ) -> list[InventoryBatch]:
        current = ref_date or today_business()
        cutoff = current + timedelta(days=warning_days)
        stmt = (
            self.base_query()
            .where(
                InventoryBatch.stock_qty > 0,
                InventoryBatch.expire_date.is_not(None),
                InventoryBatch.expire_date <= cutoff,
            )
            .order_by(asc(InventoryBatch.expire_date), asc(InventoryBatch.id))
        )
        if warehouse_id is not None:
            stmt = stmt.where(InventoryBatch.warehouse_id == warehouse_id)
        return list(db.session.scalars(stmt).all())

    def sum_stock_by_sku(
        self,
        *,
        warehouse_id: int | None = None,
        exclude_expired: bool = False,
        ref_date: date | None = None,
    ) -> list[dict[str, Any]]:
        stmt = (
            select(
                InventoryBatch.sku_id,
                func.sum(InventoryBatch.stock_qty).label("stock_qty"),
                func.sum(InventoryBatch.available_qty).label("available_qty"),
                func.sum(InventoryBatch.locked_qty).label("locked_qty"),
            )
            .where(
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            .group_by(InventoryBatch.sku_id)
        )
        if warehouse_id is not None:
            stmt = stmt.where(InventoryBatch.warehouse_id == warehouse_id)
        if exclude_expired:
            current = ref_date or today_business()
            stmt = stmt.where(
                (InventoryBatch.expire_date.is_(None))
                | (InventoryBatch.expire_date >= current)
            )
        return [dict(r) for r in db.session.execute(stmt).mappings().all()]
