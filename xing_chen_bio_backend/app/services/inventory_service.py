"""Inventory service aligned with `inventory_batch` (chk_batch_qty) and `inventory_log`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO, InventoryLogType, InventoryRefType, QualityStatus
from app.core.exceptions import BusinessError, NotFoundError, StockShortageError
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryLog
from app.repositories.inventory_repo import InventoryRepository
from app.schemas.inventory import BatchInboundSchema
from app.utils.date_util import days_until_expiry, today_utc


@dataclass
class FefoSlice:
    """Planned or executed deduction slice against a specific inventory batch."""

    batch_id: int
    batch_no: str
    qty: Decimal
    cost_price: Decimal
    expire_date: date | None


def plan_fefo_allocations(
    batches: list[dict[str, Any]],
    required_qty: Decimal,
) -> list[FefoSlice]:
    """Pure FEFO allocation planner (unit-testable without database).

    Each item in `batches` must provide:
    `id`, `batch_no`, `available_qty`, `purchase_price`, `expire_date`.
    """
    if required_qty <= 0:
        raise BusinessError("出库数量必须大于 0")

    ordered = sorted(
        batches,
        key=lambda b: (b.get("expire_date") is None, b.get("expire_date") or date.max, b["id"]),
    )

    remaining = Decimal(required_qty)
    plan: list[FefoSlice] = []
    for batch in ordered:
        avail = Decimal(batch["available_qty"])
        if avail <= 0:
            continue
        take = min(avail, remaining)
        plan.append(
            FefoSlice(
                batch_id=int(batch["id"]),
                batch_no=str(batch["batch_no"]),
                qty=take,
                cost_price=Decimal(batch.get("purchase_price") or "0"),
                expire_date=batch.get("expire_date"),
            )
        )
        remaining -= take
        if remaining <= 0:
            break

    if remaining > 0:
        raise StockShortageError(f"可用批次库存不足，尚缺数量: {remaining}")
    return plan


class InventoryService:
    """Batch-level inventory honoring `stock_qty = available_qty + locked_qty`."""

    def __init__(self) -> None:
        self.repo = InventoryRepository()

    def inbound_batch(
        self,
        *,
        company_id: int,
        payload: BatchInboundSchema,
        operator_id: int | None = None,
        commit: bool = True,
    ) -> dict[str, Any]:
        batch = db.session.scalars(
            select(InventoryBatch)
            .where(
                InventoryBatch.company_id == company_id,
                InventoryBatch.warehouse_id == payload.warehouse_id,
                InventoryBatch.sku_id == payload.sku_id,
                InventoryBatch.batch_no == payload.batch_no,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            .with_for_update()
        ).first()
        if batch is None:
            before_qty = Decimal("0.0000")
            batch = InventoryBatch(
                company_id=company_id,
                warehouse_id=payload.warehouse_id,
                sku_id=payload.sku_id,
                batch_no=payload.batch_no,
                supplier_id=payload.supplier_id,
                purchase_order_id=payload.purchase_order_id,
                purchase_item_id=payload.purchase_item_id,
                tracking_no=payload.tracking_no,
                goods_name=payload.goods_name,
                spec=payload.spec,
                weight=payload.weight,
                production_date=payload.production_date,
                expire_date=payload.expire_date,
                purchase_price=payload.purchase_price,
                stock_qty=payload.qty,
                available_qty=payload.qty,
                locked_qty=Decimal("0.0000"),
            )
            db.session.add(batch)
            db.session.flush()
        else:
            before_qty = Decimal(batch.stock_qty)
            new_stock = before_qty + payload.qty
            if new_stock > 0 and payload.purchase_price > 0:
                old_price = Decimal(batch.purchase_price or Decimal("0"))
                total_val = before_qty * old_price + payload.qty * payload.purchase_price
                batch.purchase_price = (total_val / new_stock).quantize(Decimal("0.0001"))
            batch.stock_qty = new_stock
            batch.available_qty = Decimal(batch.available_qty) + payload.qty
            if payload.tracking_no:
                batch.tracking_no = payload.tracking_no
            if payload.goods_name:
                batch.goods_name = payload.goods_name
            if payload.spec:
                batch.spec = payload.spec
            if payload.weight is not None:
                batch.weight = (Decimal(batch.weight or Decimal("0")) + payload.weight).quantize(
                    Decimal("0.0001")
                )

        log = InventoryLog(
            company_id=company_id,
            warehouse_id=payload.warehouse_id,
            batch_id=batch.id,
            sku_id=payload.sku_id,
            before_qty=before_qty,
            change_qty=payload.qty,
            after_qty=batch.stock_qty,
            type=InventoryLogType.IN.value,
            ref_type=payload.ref_type,
            ref_id=payload.ref_id,
            operator_id=operator_id,
            remark=payload.remark,
        )
        db.session.add(log)
        if commit:
            db.session.commit()
        else:
            db.session.flush()
        return batch.to_dict()

    def deduct_fefo(
        self,
        *,
        company_id: int,
        warehouse_id: int,
        sku_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.ORDER.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
        commit: bool = True,
    ) -> list[FefoSlice]:
        """Deduct stock following FEFO with row-level locks, keeping chk_batch_qty invariant."""
        candidates = self.repo.list_fefo_candidates(
            company_id=company_id,
            warehouse_id=warehouse_id,
            sku_id=sku_id,
            for_update=True,
        )
        batch_map = {b.id: b for b in candidates}
        slices = plan_fefo_allocations(
            [
                {
                    "id": b.id,
                    "batch_no": b.batch_no,
                    "available_qty": b.available_qty,
                    "purchase_price": b.purchase_price,
                    "expire_date": b.expire_date,
                }
                for b in candidates
            ],
            qty,
        )

        for sl in slices:
            batch = batch_map[sl.batch_id]
            before_qty = Decimal(batch.stock_qty)
            batch.available_qty = Decimal(batch.available_qty) - sl.qty
            batch.stock_qty = before_qty - sl.qty
            log = InventoryLog(
                company_id=company_id,
                warehouse_id=warehouse_id,
                batch_id=batch.id,
                sku_id=sku_id,
                before_qty=before_qty,
                change_qty=-sl.qty,
                after_qty=batch.stock_qty,
                type=InventoryLogType.OUT.value,
                ref_type=ref_type,
                ref_id=ref_id,
                operator_id=operator_id,
                remark=remark,
            )
            db.session.add(log)

        if commit:
            db.session.commit()
        else:
            db.session.flush()
        return slices

    def lock_batch(
        self,
        *,
        company_id: int,
        batch_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.ORDER.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
    ) -> dict[str, Any]:
        batch = db.session.scalars(
            select(InventoryBatch)
            .where(
                InventoryBatch.id == batch_id,
                InventoryBatch.company_id == company_id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            .with_for_update()
        ).first()
        if batch is None:
            raise NotFoundError("库存批次不存在")
        if Decimal(batch.available_qty) < qty:
            raise StockShortageError("批次可用库存不足，无法锁定")
        before_avail = Decimal(batch.available_qty)
        batch.available_qty = before_avail - qty
        batch.locked_qty = Decimal(batch.locked_qty) + qty
        db.session.add(
            InventoryLog(
                company_id=company_id,
                warehouse_id=batch.warehouse_id,
                batch_id=batch.id,
                sku_id=batch.sku_id,
                before_qty=before_avail,
                change_qty=-qty,
                after_qty=batch.available_qty,
                type=InventoryLogType.LOCK.value,
                ref_type=ref_type,
                ref_id=ref_id,
                operator_id=operator_id,
                remark=remark,
            )
        )
        db.session.commit()
        return batch.to_dict()

    def unlock_batch(
        self,
        *,
        company_id: int,
        batch_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.ORDER.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
    ) -> dict[str, Any]:
        batch = db.session.scalars(
            select(InventoryBatch)
            .where(
                InventoryBatch.id == batch_id,
                InventoryBatch.company_id == company_id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            .with_for_update()
        ).first()
        if batch is None:
            raise NotFoundError("库存批次不存在")
        if Decimal(batch.locked_qty) < qty:
            raise BusinessError("解锁数量超过当前锁定数量")
        before_avail = Decimal(batch.available_qty)
        batch.locked_qty = Decimal(batch.locked_qty) - qty
        batch.available_qty = before_avail + qty
        db.session.add(
            InventoryLog(
                company_id=company_id,
                warehouse_id=batch.warehouse_id,
                batch_id=batch.id,
                sku_id=batch.sku_id,
                before_qty=before_avail,
                change_qty=qty,
                after_qty=batch.available_qty,
                type=InventoryLogType.UNLOCK.value,
                ref_type=ref_type,
                ref_id=ref_id,
                operator_id=operator_id,
                remark=remark,
            )
        )
        db.session.commit()
        return batch.to_dict()

    def restock_from_return(
        self,
        *,
        company_id: int,
        batch_id: int,
        qty: Decimal,
        quality_status: QualityStatus,
        return_id: int,
        operator_id: int | None = None,
        commit: bool = False,
    ) -> InventoryBatch:
        """Restock returned goods per `sales_return_item.quality_status` (1/2/3)."""
        batch = db.session.scalars(
            self.repo.base_query(company_id=company_id)
            .where(InventoryBatch.id == batch_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if batch is None:
            raise NotFoundError("退货关联原批次不存在")

        if quality_status == QualityStatus.GOOD_RESTOCK:
            before_qty = Decimal(batch.stock_qty)
            batch.stock_qty = before_qty + qty
            batch.available_qty = Decimal(batch.available_qty) + qty
            target_batch = batch
            change_qty = qty
            remark = "退货质检良品回库"
        elif quality_status == QualityStatus.DEFECT_QUARANTINE:
            # Quarantine stock stored in locked_qty so FEFO never picks it up
            q_batch_no = f"{batch.batch_no}-DEFECT"
            target_batch = self.repo.get_batch_by_key(
                company_id=company_id,
                warehouse_id=batch.warehouse_id,
                sku_id=batch.sku_id,
                batch_no=q_batch_no,
                for_update=True,
            )
            if target_batch is None:
                before_qty = Decimal("0.0000")
                target_batch = InventoryBatch(
                    company_id=company_id,
                    warehouse_id=batch.warehouse_id,
                    sku_id=batch.sku_id,
                    batch_no=q_batch_no,
                    supplier_id=batch.supplier_id,
                    purchase_order_id=batch.purchase_order_id,
                    purchase_item_id=batch.purchase_item_id,
                    production_date=batch.production_date,
                    expire_date=batch.expire_date,
                    purchase_price=batch.purchase_price,
                    stock_qty=qty,
                    available_qty=Decimal("0.0000"),
                    locked_qty=qty,
                )
                db.session.add(target_batch)
                db.session.flush()
            else:
                before_qty = Decimal(target_batch.stock_qty)
                target_batch.stock_qty = before_qty + qty
                target_batch.locked_qty = Decimal(target_batch.locked_qty) + qty
            change_qty = qty
            remark = "退货质检次品隔离(锁定不可售)"
        else:
            # QualityStatus.SCRAP: record audit trail without adding back sellable stock
            target_batch = batch
            before_qty = Decimal(batch.stock_qty)
            change_qty = Decimal("0.0000")
            remark = f"退货报损销毁(数量={qty})"

        db.session.add(
            InventoryLog(
                company_id=company_id,
                warehouse_id=target_batch.warehouse_id,
                batch_id=target_batch.id,
                sku_id=target_batch.sku_id,
                before_qty=before_qty,
                change_qty=change_qty,
                after_qty=target_batch.stock_qty,
                type=InventoryLogType.RETURN.value,
                ref_type=InventoryRefType.RETURN.value,
                ref_id=return_id,
                operator_id=operator_id,
                remark=remark,
            )
        )
        if commit:
            db.session.commit()
        else:
            db.session.flush()
        return target_batch

    def list_expiry_alerts(
        self,
        *,
        company_id: int,
        warning_days: int = 90,
        warehouse_id: int | None = None,
    ) -> list[dict[str, Any]]:
        today = today_utc()
        batches = self.repo.list_near_expiry_batches(
            company_id=company_id,
            warning_days=warning_days,
            warehouse_id=warehouse_id,
            ref_date=today,
        )
        alerts: list[dict[str, Any]] = []
        for b in batches:
            remaining = days_until_expiry(b.expire_date, ref_date=today) if b.expire_date else None
            row = b.to_dict()
            row["days_remaining"] = remaining
            row["is_expired"] = remaining is not None and remaining < 0
            alerts.append(row)
        return alerts
