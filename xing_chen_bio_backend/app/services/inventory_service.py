"""Inventory service aligned with `inventory_batch` (chk_batch_qty) and `inventory_log`."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.core.constants import (
    DELETED_AT_ZERO,
    InboundType,
    InventoryLogType,
    InventoryRefType,
    QualityStatus,
)
from app.core.exceptions import BusinessError, ConflictError, NotFoundError, StockShortageError
from app.extensions import db
from app.models.inventory import InboundNoSeq, InventoryBatch, InventoryLog
from app.models.org import Warehouse
from app.models.partner import Supplier
from app.models.product import Product, ProductSku
from app.repositories.inventory_repo import InventoryRepository
from app.schemas.inventory import (
    BatchInboundBatchSchema,
    BatchInboundSchema,
)
from app.services.auth_service import AuthService
from app.services.idempotency_service import IdempotencyService
from app.utils.codegen import allocate_daily_seq, format_batch_no, format_inbound_no, today_cn
from app.utils.date_util import days_until_expiry, today_business
from app.utils.unit_util import normalize_weight_to_kg


def is_quarantine_batch_no(batch_no: str | None) -> bool:
    """Return True when `batch_no` carries a system-reserved quarantine suffix (-DEFECT / -EXPIRED)."""
    return str(batch_no or "").strip().upper().endswith(("-DEFECT", "-EXPIRED"))


def _is_duplicate_key_error(exc: IntegrityError) -> bool:
    orig = getattr(exc, "orig", None)
    orig_args = getattr(orig, "args", ()) if orig is not None else ()
    if orig_args and orig_args[0] == 1062:
        return True
    msg = str(orig or exc).lower()
    return "1062" in msg or "duplicate entry" in msg or "unique constraint failed" in msg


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

    def _resolve_warehouse_code(self, *, warehouse_id: int) -> str:
        if warehouse_id and warehouse_id > 0:
            code = db.session.scalar(
                select(Warehouse.warehouse_code).where(
                    Warehouse.id == warehouse_id,
                    Warehouse.deleted_at == DELETED_AT_ZERO,
                )
            )
            if code and code.strip():
                return code.strip().upper()
            return f"WH{warehouse_id}"
        return "WH0"

    def _assert_inbound_targets(
        self,
        *,
        payload: BatchInboundSchema,
    ) -> None:
        """Validate that the warehouse / SKU / supplier referenced by an inbound really belong to the tenant.

        Without this check a typo (or a hostile payload) creates orphan batches that no
        warehouse or SKU page can ever reach, and silently corrupts stock totals.
        """
        if payload.warehouse_id <= 0:
            raise BusinessError("入库仓库 ID 必须大于 0")
        warehouse = db.session.scalars(
            select(Warehouse).where(
                Warehouse.id == payload.warehouse_id,
                Warehouse.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if warehouse is None:
            raise NotFoundError(f"入库仓库 #{payload.warehouse_id} 不存在或已删除")
        if int(warehouse.is_enable or 0) != 1:
            raise BusinessError(f"入库仓库「{warehouse.warehouse_name}」已停用，禁止入库")

        sku = db.session.scalars(
            select(ProductSku).where(
                ProductSku.id == payload.sku_id,
                ProductSku.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if sku is None:
            raise NotFoundError(f"入库 SKU #{payload.sku_id} 不存在或已删除")
        if int(sku.status or 0) != 1:
            raise BusinessError(f"入库 SKU「{sku.sku_code}」已停用，禁止入库")

        supplier = db.session.scalars(
            select(Supplier).where(
                Supplier.id == payload.supplier_id,
                Supplier.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if supplier is None:
            raise NotFoundError(f"入库供应商 #{payload.supplier_id} 不存在或已删除")
        if int(supplier.status or 0) != 1:
            raise BusinessError(f"入库供应商「{supplier.supplier_name}」已停用，禁止入库")

    def preview_inbound_no(
        self,
        *,
        inbound_type: InboundType | str = InboundType.CG,
        warehouse_id: int = 0,
        biz_date: date | None = None,
    ) -> dict[str, Any]:
        """Preview the next daily per-warehouse inbound number without consuming the sequence."""
        clean_type = (
            inbound_type.value if isinstance(inbound_type, InboundType) else str(inbound_type)
        ).strip().upper()
        d = biz_date or today_cn()
        date_str = d.strftime("%Y%m%d")
        wh_code = self._resolve_warehouse_code(warehouse_id=warehouse_id)

        row = db.session.scalars(
            select(InboundNoSeq).where(
                InboundNoSeq.inbound_type == clean_type,
                InboundNoSeq.biz_date == date_str,
                InboundNoSeq.warehouse_code == wh_code,
            )
        ).first()
        next_seq = int(row.current_seq if row else 0) + 1
        return {
            "inbound_no": format_inbound_no(clean_type, wh_code, next_seq, biz_date=d),
            "inbound_type": clean_type,
            "biz_date": date_str,
            "warehouse_code": wh_code,
            "next_seq": next_seq,
        }

    def next_inbound_no(
        self,
        *,
        inbound_type: InboundType | str = InboundType.CG,
        warehouse_id: int = 0,
        biz_date: date | None = None,
        commit: bool = False,
    ) -> str:
        """Atomically allocate the next daily per-warehouse per-type inbound number.

        Format: {TYPE}{YYYYMMDD}-{WH_CODE}-{SEQ:04d}, e.g. CG20261202-WK-0001.
        Same type + same warehouse + same day increments 0001 -> 0002 -> ...;
        next day automatically resets to 0001.
        """
        clean_type = (
            inbound_type.value if isinstance(inbound_type, InboundType) else str(inbound_type)
        ).strip().upper()
        d = biz_date or today_cn()
        date_str = d.strftime("%Y%m%d")
        wh_code = self._resolve_warehouse_code(warehouse_id=warehouse_id)

        seq = allocate_daily_seq(
            inbound_type=clean_type,
            biz_date_str=date_str,
            warehouse_code=wh_code,
        )
        if commit:
            db.session.commit()
        return format_inbound_no(clean_type, wh_code, seq, biz_date=d)

    def next_batch_no(
        self,
        *,
        biz_date: date | None = None,
        commit: bool = False,
    ) -> str:
        """Atomically allocate an independent daily material batch number: LOT{YYYYMMDD}-{SEQ:04d}."""
        d = biz_date or today_cn()
        date_str = d.strftime("%Y%m%d")

        seq = allocate_daily_seq(
            inbound_type="LOT",
            biz_date_str=date_str,
            warehouse_code="LOT",
        )
        if commit:
            db.session.commit()
        return format_batch_no(seq, biz_date=d)

    @staticmethod
    def _sqlite_lock_batches(*conditions: Any) -> None:
        if db.engine.dialect.name == "sqlite":
            db.session.execute(
                update(InventoryBatch)
                .where(*conditions)
                .values(updated_at=InventoryBatch.updated_at)
                .execution_options(synchronize_session=False)
            )

    @staticmethod
    def batch_lock_sort_key(
        warehouse_id: int, sku_id: int, batch_no: str | None, orig_idx: int = 0
    ) -> tuple[int, int, str, int]:
        return (int(warehouse_id), int(sku_id), (batch_no or "").strip(), orig_idx)

    @staticmethod
    def _check_batch_op_idempotency(
        *,
        biz_type: str,
        explicit_key_raw: str,
        fingerprint_payload: dict[str, Any],
        conflict_label: str,
    ) -> tuple[str, bool, str, dict[str, Any] | None]:
        request_fingerprint = IdempotencyService.build_auto_key(
            biz_type=biz_type,
            fingerprint_payload=fingerprint_payload,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(explicit_key_raw)
        idem_key, existing_ref, is_explicit_idem = IdempotencyService.check_key(
            biz_type=biz_type,
            explicit_key=explicit_idem_key,
            fingerprint_payload=fingerprint_payload,
            conflict_label=conflict_label,
        )
        if explicit_idem_key and existing_ref is not None:
            if not IdempotencyService.fingerprint_matches(
                biz_type=biz_type,
                effective_key=idem_key,
                expected_fingerprint=request_fingerprint,
            ):
                raise ConflictError(
                    f"{conflict_label}幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                )
            replay_data = IdempotencyService.replay_response(
                biz_type=biz_type,
                effective_key=idem_key,
                expected_fingerprint=request_fingerprint,
            )
            if not isinstance(replay_data, dict):
                raise ConflictError(
                    f"{conflict_label}幂等键「{idem_key}」已处理，已拦截重复提交"
                )
            replay = dict(replay_data)
            replay["idempotent_replay"] = True
            return idem_key, is_explicit_idem, request_fingerprint, replay
        return idem_key, is_explicit_idem, request_fingerprint, None

    def _merge_into_existing_batch(
        self,
        *,
        batch: InventoryBatch,
        payload: BatchInboundSchema,
        effective_inbound_no: str,
        effective_batch_no: str,
        inbound_type_val: str,
        weight_kg: Decimal | None = None,
    ) -> Decimal:
        if is_quarantine_batch_no(batch.batch_no) or is_quarantine_batch_no(effective_batch_no):
            raise BusinessError(
                f"批号「{effective_batch_no}」为次品/过期隔离批次，禁止合入可售库存，请更换批号"
            )
        before_qty = Decimal(batch.stock_qty)
        if before_qty > Decimal("0.0000"):
            if int(batch.supplier_id) != int(payload.supplier_id):
                raise BusinessError(
                    f"同仓同SKU批号「{effective_batch_no}」已绑定其他供应商(#{batch.supplier_id})，"
                    "禁止不同供应商混批入库，请核对或更换批号"
                )
            if (
                batch.expire_date is not None
                and payload.expire_date is not None
                and batch.expire_date != payload.expire_date
            ):
                raise BusinessError(
                    f"批号「{effective_batch_no}」保质期到期日与在库批次不一致"
                    f"（在库 {batch.expire_date} vs 本次 {payload.expire_date}），禁止混批入库"
                )
            if (
                batch.production_date is not None
                and payload.production_date is not None
                and batch.production_date != payload.production_date
            ):
                raise BusinessError(
                    f"批号「{effective_batch_no}」生产日期与在库批次不一致"
                    f"（在库 {batch.production_date} vs 本次 {payload.production_date}），禁止混批入库"
                )
        else:
            batch.supplier_id = payload.supplier_id
            batch.purchase_order_id = payload.purchase_order_id
            batch.purchase_item_id = payload.purchase_item_id
            batch.production_date = payload.production_date
            batch.expire_date = payload.expire_date

        if batch.expire_date is not None and batch.expire_date < today_business():
            raise BusinessError(
                f"批号「{effective_batch_no}」在库批次已过期（{batch.expire_date}），不能继续合入可售库存"
            )
        if batch.production_date is None and payload.production_date is not None:
            batch.production_date = payload.production_date
        if batch.expire_date is None and payload.expire_date is not None:
            batch.expire_date = payload.expire_date

        new_stock = before_qty + payload.qty
        if new_stock > Decimal("0.0000"):
            old_price = Decimal(batch.purchase_price or Decimal("0.0000"))
            total_val = before_qty * old_price + payload.qty * Decimal(payload.purchase_price)
            batch.purchase_price = (total_val / new_stock).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
        batch.stock_qty = new_stock
        batch.available_qty = Decimal(batch.available_qty) + payload.qty
        batch.inbound_no = effective_inbound_no
        batch.inbound_type = inbound_type_val
        if payload.tracking_no:
            batch.tracking_no = payload.tracking_no
        if payload.goods_name:
            batch.goods_name = payload.goods_name
        if payload.spec:
            batch.spec = payload.spec
        if weight_kg is not None:
            base_weight = Decimal(batch.weight or Decimal("0")) if before_qty > 0 else Decimal("0")
            batch.weight = (base_weight + weight_kg).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            )
        return before_qty

    def inbound_batch(
        self,
        *,
        payload: BatchInboundSchema,
        operator_id: int | None = None,
        commit: bool = True,
    ) -> dict[str, Any]:
        try:
            idem_key = ""
            is_explicit_idem = False
            inbound_request_fingerprint: str | None = None
            if commit:
                inbound_fingerprint = payload.model_dump(mode="json")
                inbound_fingerprint.pop("idempotency_key", None)
                inbound_request_fingerprint = IdempotencyService.build_auto_key(
                    biz_type="inventory_manual_inbound",
                    fingerprint_payload=inbound_fingerprint,
                )
                explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
                idem_key, existing_batch_id, is_explicit_idem = IdempotencyService.check_key(
                    biz_type="inventory_manual_inbound",
                    explicit_key=explicit_idem_key,
                    fingerprint_payload=inbound_fingerprint,
                    conflict_label="手工入库",
                )
                if existing_batch_id is not None:
                    if not IdempotencyService.fingerprint_matches(
                        biz_type="inventory_manual_inbound",
                        effective_key=idem_key,
                        expected_fingerprint=inbound_request_fingerprint,
                    ):
                        raise ConflictError(
                            f"手工入库幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                        )
                    existing_batch = db.session.get(InventoryBatch, int(existing_batch_id))
                    if existing_batch is not None:
                        replay = existing_batch.to_dict()
                        replay["idempotent_replay"] = True
                        return replay

            self._assert_inbound_targets(payload=payload)
            if (
                payload.expire_date is not None
                and payload.production_date is not None
                and payload.expire_date < payload.production_date
            ):
                raise BusinessError("有效期不得早于生产日期")
            # 过期物料不允许再入"可售库存"，否则 FEFO 永远取不到、库存永久沉淀无法核销
            if payload.expire_date is not None and payload.expire_date < today_business():
                raise BusinessError("该批次已过期，不能入库为可售库存；如需登记请走报废/退货流程")
            if is_quarantine_batch_no(payload.batch_no):
                raise BusinessError(
                    f"批号「{(payload.batch_no or '').strip()}」为系统保留的次品/过期隔离后缀，禁止直接入库为可售库存，请更换批号"
                )

            weight_kg = (
                normalize_weight_to_kg(payload.weight, payload.weight_unit)
                if payload.weight is not None
                else None
            )

            inbound_type_val = payload.inbound_type.value
            effective_inbound_no = (payload.inbound_no or "").strip()
            if not effective_inbound_no:
                effective_inbound_no = self.next_inbound_no(
                    inbound_type=payload.inbound_type,
                    warehouse_id=payload.warehouse_id,
                    biz_date=payload.biz_date,
                    commit=False,
                )
            effective_batch_no = (payload.batch_no or "").strip()
            if not effective_batch_no:
                effective_batch_no = self.next_batch_no(
                    biz_date=payload.biz_date,
                    commit=False,
                )
            if is_quarantine_batch_no(effective_batch_no):
                raise BusinessError(
                    f"批号「{effective_batch_no}」为系统保留的次品/过期隔离后缀，禁止直接入库为可售库存，请更换批号"
                )

            batch_conds = (
                InventoryBatch.warehouse_id == payload.warehouse_id,
                InventoryBatch.sku_id == payload.sku_id,
                InventoryBatch.batch_no == effective_batch_no,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            self._sqlite_lock_batches(*batch_conds)
            batch = db.session.scalars(
                select(InventoryBatch)
                .where(*batch_conds)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                try:
                    with db.session.begin_nested():
                        before_qty = Decimal("0.0000")
                        batch = InventoryBatch(
                            warehouse_id=payload.warehouse_id,
                            sku_id=payload.sku_id,
                            inbound_no=effective_inbound_no,
                            inbound_type=inbound_type_val,
                            batch_no=effective_batch_no,
                            supplier_id=payload.supplier_id,
                            purchase_order_id=payload.purchase_order_id,
                            purchase_item_id=payload.purchase_item_id,
                            tracking_no=payload.tracking_no,
                            goods_name=payload.goods_name,
                            spec=payload.spec,
                            weight=weight_kg,
                            production_date=payload.production_date,
                            expire_date=payload.expire_date,
                            purchase_price=payload.purchase_price,
                            stock_qty=payload.qty,
                            available_qty=payload.qty,
                            locked_qty=Decimal("0.0000"),
                        )
                        db.session.add(batch)
                        db.session.flush()
                except IntegrityError as exc:
                    if not _is_duplicate_key_error(exc):
                        raise
                    self._sqlite_lock_batches(*batch_conds)
                    batch = db.session.scalars(
                        select(InventoryBatch)
                        .where(*batch_conds)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    ).first()
                    if batch is None:
                        raise
                    before_qty = self._merge_into_existing_batch(
                        batch=batch,
                        payload=payload,
                        effective_inbound_no=effective_inbound_no,
                        effective_batch_no=effective_batch_no,
                        inbound_type_val=inbound_type_val,
                        weight_kg=weight_kg,
                    )
            else:
                before_qty = self._merge_into_existing_batch(
                    batch=batch,
                    payload=payload,
                    effective_inbound_no=effective_inbound_no,
                    effective_batch_no=effective_batch_no,
                    inbound_type_val=inbound_type_val,
                    weight_kg=weight_kg,
                )

            inbound_ref_defaults = {
                InboundType.CG.value: InventoryRefType.PURCHASE.value,
                InboundType.TH.value: InventoryRefType.RETURN.value,
                InboundType.XT.value: InventoryRefType.TRANSFER.value,
                InboundType.SC.value: InventoryRefType.PRODUCTION.value,
            }
            effective_ref_type = (
                (payload.ref_type or "").strip()
                or inbound_ref_defaults.get(
                    inbound_type_val, InventoryRefType.PURCHASE.value
                )
            )[:20]

            log = InventoryLog(
                warehouse_id=payload.warehouse_id,
                batch_id=batch.id,
                sku_id=payload.sku_id,
                before_qty=before_qty,
                change_qty=payload.qty,
                after_qty=batch.stock_qty,
                type=InventoryLogType.IN.value,
                inbound_no=effective_inbound_no,
                ref_type=effective_ref_type,
                ref_id=payload.ref_id,
                operator_id=operator_id,
                remark=(payload.remark or "")[:255],
            )
            db.session.add(log)
            if commit:
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="inventory",
                    action="inbound",
                    biz_id=batch.id,
                    detail={
                        "inbound_no": effective_inbound_no,
                        "inbound_type": inbound_type_val,
                        "warehouse_id": payload.warehouse_id,
                        "sku_id": payload.sku_id,
                        "batch_no": effective_batch_no,
                        "qty": str(payload.qty),
                    },
                )
                IdempotencyService.record_key(
                    biz_type="inventory_manual_inbound",
                    effective_key=idem_key,
                    biz_id=batch.id,
                    is_explicit=is_explicit_idem,
                    conflict_label="手工入库幂等键",
                    request_fingerprint=inbound_request_fingerprint,
                )
                db.session.commit()
            else:
                db.session.flush()
            return batch.to_dict()
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def inbound_batches_bulk(
        self,
        *,
        payload: BatchInboundBatchSchema,
        operator_id: int | None = None,
    ) -> dict[str, Any]:
        """Atomically inbound multiple SKU / supplier lines under one shared inbound_no."""
        bulk_fingerprint = payload.model_dump(mode="json")
        bulk_fingerprint.pop("idempotency_key", None)
        bulk_request_fingerprint = IdempotencyService.build_auto_key(
            biz_type="inventory_manual_inbound_bulk",
            fingerprint_payload=bulk_fingerprint,
        )
        explicit_idem_key = IdempotencyService.resolve_explicit_key(payload.idempotency_key)
        idem_key, _, is_explicit_idem = IdempotencyService.check_key(
            biz_type="inventory_manual_inbound_bulk",
            explicit_key=explicit_idem_key,
            fingerprint_payload=bulk_fingerprint,
            conflict_label="批量手工入库",
        )
        if explicit_idem_key:
            if not IdempotencyService.fingerprint_matches(
                biz_type="inventory_manual_inbound_bulk",
                effective_key=idem_key,
                expected_fingerprint=bulk_request_fingerprint,
            ):
                raise ConflictError(
                    f"批量入库幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                )
            replay_data = IdempotencyService.replay_response(
                biz_type="inventory_manual_inbound_bulk",
                effective_key=idem_key,
                expected_fingerprint=bulk_request_fingerprint,
            )
            if replay_data is not None:
                replay_data["idempotent_replay"] = True
                return replay_data

        try:
            shared_inbound_no = (payload.inbound_no or "").strip()
            if not shared_inbound_no:
                shared_inbound_no = self.next_inbound_no(
                    inbound_type=payload.inbound_type,
                    warehouse_id=payload.warehouse_id,
                    biz_date=payload.biz_date,
                    commit=False,
                )

            header_remark = (payload.remark or "").strip()
            indexed_lines = list(enumerate(payload.items))
            indexed_lines.sort(
                key=lambda pair: self.batch_lock_sort_key(
                    payload.warehouse_id, pair[1].sku_id, pair[1].batch_no, pair[0]
                )
            )
            ordered_batches: list[dict[str, Any] | None] = [None] * len(payload.items)
            for orig_idx, line in indexed_lines:
                line_remark = (line.remark or "").strip()
                combined_remark = (
                    f"{header_remark}；{line_remark}"
                    if header_remark and line_remark
                    else (line_remark or header_remark)
                )[:255]
                single_payload = BatchInboundSchema(
                    warehouse_id=payload.warehouse_id,
                    sku_id=line.sku_id,
                    inbound_type=payload.inbound_type,
                    inbound_no=shared_inbound_no,
                    batch_no=(line.batch_no or "").strip(),
                    supplier_id=line.supplier_id,
                    qty=line.qty,
                    purchase_price=line.purchase_price,
                    production_date=line.production_date,
                    expire_date=line.expire_date,
                    biz_date=payload.biz_date,
                    ref_type=payload.ref_type,
                    remark=combined_remark,
                )
                ordered_batches[orig_idx] = self.inbound_batch(
                    payload=single_payload,
                    operator_id=operator_id,
                    commit=False,
                )
            created_batches = [b for b in ordered_batches if b is not None]

            AuthService.record_audit(
                operator_id=operator_id,
                module="inventory",
                action="inbound_batch_bulk",
                biz_id=shared_inbound_no,
                detail={
                    "inbound_no": shared_inbound_no,
                    "inbound_type": payload.inbound_type.value,
                    "warehouse_id": payload.warehouse_id,
                    "item_count": len(created_batches),
                    "supplier_ids": sorted({int(line.supplier_id) for line in payload.items}),
                    "sku_ids": sorted({int(line.sku_id) for line in payload.items}),
                },
            )
            result = {
                "inbound_no": shared_inbound_no,
                "inbound_type": payload.inbound_type.value,
                "warehouse_id": payload.warehouse_id,
                "count": len(created_batches),
                "batches": created_batches,
            }
            IdempotencyService.record_key(
                biz_type="inventory_manual_inbound_bulk",
                effective_key=idem_key,
                biz_id=shared_inbound_no,
                is_explicit=is_explicit_idem,
                conflict_label="批量入库幂等键",
                response_data=result,
                request_fingerprint=bulk_request_fingerprint,
            )
            db.session.commit()
            return result
        except Exception:
            db.session.rollback()
            raise

    @staticmethod
    def _fmt_qty(val: Decimal) -> str:
        text = format(Decimal(val).normalize(), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    def deduct_fefo(
        self,
        *,
        warehouse_id: int,
        sku_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.ORDER.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
        commit: bool = True,
        idempotency_key: str = "",
    ) -> list[FefoSlice]:
        """Deduct stock following FEFO with row-level locks, keeping chk_batch_qty invariant."""
        try:
            idem_key = ""
            is_explicit_idem = False
            deduct_request_fingerprint: str | None = None
            if commit:
                deduct_fingerprint = {
                    "warehouse_id": warehouse_id,
                    "sku_id": sku_id,
                    "qty": qty,
                    "ref_type": ref_type,
                    "ref_id": ref_id,
                    "remark": remark,
                }
                deduct_request_fingerprint = IdempotencyService.build_auto_key(
                    biz_type="inventory_fefo_deduct",
                    fingerprint_payload=deduct_fingerprint,
                )
                explicit_idem_key = IdempotencyService.resolve_explicit_key(idempotency_key)
                idem_key, existing_deduct_ref, is_explicit_idem = IdempotencyService.check_key(
                    biz_type="inventory_fefo_deduct",
                    explicit_key=explicit_idem_key,
                    fingerprint_payload=deduct_fingerprint,
                    conflict_label="FEFO库存扣减",
                )
                if explicit_idem_key and existing_deduct_ref is not None:
                    if not IdempotencyService.fingerprint_matches(
                        biz_type="inventory_fefo_deduct",
                        effective_key=idem_key,
                        expected_fingerprint=deduct_request_fingerprint,
                    ):
                        raise ConflictError(
                            f"FEFO库存扣减幂等键「{idem_key}」已用于另一笔不同请求，已拦截重复提交"
                        )
                    replay_data = IdempotencyService.replay_response(
                        biz_type="inventory_fefo_deduct",
                        effective_key=idem_key,
                        expected_fingerprint=deduct_request_fingerprint,
                    )
                    if not replay_data:
                        raise ConflictError(
                            f"FEFO库存扣减幂等键「{idem_key}」已处理，已拦截重复扣减"
                        )
                    return [
                        FefoSlice(
                            batch_id=int(item["batch_id"]),
                            batch_no=str(item.get("batch_no") or ""),
                            qty=Decimal(str(item["qty"])),
                            cost_price=Decimal(str(item.get("cost_price") or "0")),
                            expire_date=(
                                date.fromisoformat(item["expire_date"])
                                if item.get("expire_date")
                                else None
                            ),
                        )
                        for item in replay_data
                    ]

            if db.engine.dialect.name == "sqlite":
                # SQLite ignores SELECT ... FOR UPDATE; take the writer lock before reading stock
                db.session.execute(
                    update(InventoryBatch)
                    .where(
                        InventoryBatch.warehouse_id == warehouse_id,
                        InventoryBatch.sku_id == sku_id,
                        InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    )
                    .values(updated_at=InventoryBatch.updated_at)
                    .execution_options(synchronize_session=False)
                )
            candidates = self.repo.list_fefo_candidates(
                warehouse_id=warehouse_id,
                sku_id=sku_id,
                for_update=True,
            )
            batch_map = {b.id: b for b in candidates}
            try:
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
            except StockShortageError as exc:
                wh_name = (
                    db.session.scalar(
                        select(Warehouse.warehouse_name).where(
                            Warehouse.id == warehouse_id,
                            )
                    )
                    or f"仓库 #{warehouse_id}"
                )
                sku_row = db.session.execute(
                    select(
                        Product.product_name,
                        ProductSku.sku_code,
                        ProductSku.package_size,
                        ProductSku.base_unit,
                    )
                    .outerjoin(Product, Product.id == ProductSku.product_id)
                    .where(
                        ProductSku.id == sku_id,
                        )
                ).first()
                if sku_row:
                    prod_name, sku_code, pkg_size, base_unit = sku_row
                    label_name = prod_name or sku_code or f"SKU #{sku_id}"
                    spec_part = f"({pkg_size})" if pkg_size else ""
                    goods_label = f"「{label_name}{spec_part}」"
                    unit = base_unit or ""
                else:
                    goods_label = f"「SKU #{sku_id}」"
                    unit = ""
                avail_total = sum((Decimal(b.available_qty) for b in candidates), Decimal("0"))
                shortage = max(Decimal(qty) - avail_total, Decimal("0"))
                raise StockShortageError(
                    f"【{wh_name}】{goods_label}可用库存不足：当前可用 {self._fmt_qty(avail_total)}{unit}，"
                    f"本次需出库 {self._fmt_qty(qty)}{unit}，尚缺 {self._fmt_qty(shortage)}{unit}"
                ) from exc

            for sl in slices:
                batch = batch_map[sl.batch_id]
                before_qty = Decimal(batch.stock_qty)
                if Decimal(batch.available_qty) < sl.qty:
                    raise StockShortageError("并发扣减导致批次可用库存不足，请刷新重试")
                batch.available_qty = Decimal(batch.available_qty) - sl.qty
                batch.stock_qty = before_qty - sl.qty
                log = InventoryLog(
                    warehouse_id=warehouse_id,
                    batch_id=batch.id,
                    sku_id=sku_id,
                    before_qty=before_qty,
                    change_qty=-sl.qty,
                    after_qty=batch.stock_qty,
                    type=InventoryLogType.OUT.value,
                    ref_type=(ref_type or "")[:20],
                    ref_id=ref_id,
                    operator_id=operator_id,
                    remark=(remark or "")[:255],
                )
                db.session.add(log)

            if commit:
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="inventory",
                    action="fefo_deduct",
                    biz_id=ref_id or sku_id,
                    detail={
                        "warehouse_id": warehouse_id,
                        "sku_id": sku_id,
                        "qty": str(qty),
                        "ref_type": ref_type,
                        "ref_id": ref_id,
                        "batches": [{"batch_id": s.batch_id, "qty": str(s.qty)} for s in slices],
                    },
                )
                IdempotencyService.record_key(
                    biz_type="inventory_fefo_deduct",
                    effective_key=idem_key,
                    biz_id=ref_id or sku_id,
                    is_explicit=is_explicit_idem,
                    conflict_label="FEFO扣减幂等键",
                    request_fingerprint=deduct_request_fingerprint,
                    response_data=[
                        {
                            "batch_id": s.batch_id,
                            "batch_no": s.batch_no,
                            "qty": str(s.qty),
                            "cost_price": str(s.cost_price),
                            "expire_date": s.expire_date.isoformat() if s.expire_date else None,
                        }
                        for s in slices
                    ],
                )
                db.session.commit()
            else:
                db.session.flush()
            return slices
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def deduct_specific_batch(
        self,
        *,
        warehouse_id: int,
        batch_id: int,
        sku_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.SAMPLE.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
        commit: bool = False,
    ) -> FefoSlice:
        """Deduct stock from an explicitly specified batch with row-level lock and expiry check."""
        try:
            if qty <= Decimal("0"):
                raise BusinessError("出库数量必须大于 0")
            conds = (
                InventoryBatch.id == batch_id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            self._sqlite_lock_batches(*conds)
            batch = db.session.scalars(
                select(InventoryBatch)
                .where(*conds)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                raise NotFoundError(f"指定出库批次 #{batch_id} 不存在或已删除")
            if int(batch.warehouse_id) != int(warehouse_id):
                raise BusinessError(f"指定批次「{batch.batch_no}」不属于所选出库仓库")
            if int(batch.sku_id) != int(sku_id):
                raise BusinessError(f"指定批次「{batch.batch_no}」与出库 SKU 不匹配")
            if is_quarantine_batch_no(batch.batch_no):
                raise BusinessError(
                    f"指定批次「{batch.batch_no}」为次品/过期隔离批次，禁止直接出库"
                )
            if batch.expire_date is not None and batch.expire_date < today_business():
                raise BusinessError(f"指定批次「{batch.batch_no}」已过期（{batch.expire_date}），禁止出库")
            if Decimal(batch.available_qty) < qty:
                raise StockShortageError(
                    f"指定批次「{batch.batch_no}」可用库存不足：当前可用 {self._fmt_qty(Decimal(batch.available_qty))}，"
                    f"本次需出库 {self._fmt_qty(qty)}"
                )
            before_qty = Decimal(batch.stock_qty)
            batch.available_qty = Decimal(batch.available_qty) - qty
            batch.stock_qty = before_qty - qty
            db.session.add(
                InventoryLog(
                    warehouse_id=batch.warehouse_id,
                    batch_id=batch.id,
                    sku_id=batch.sku_id,
                    before_qty=before_qty,
                    change_qty=-qty,
                    after_qty=batch.stock_qty,
                    type=InventoryLogType.OUT.value,
                    ref_type=(ref_type or "")[:20],
                    ref_id=ref_id,
                    operator_id=operator_id,
                    remark=(remark or "")[:255],
                )
            )
            if commit:
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="inventory",
                    action="deduct_specific_batch",
                    biz_id=batch.id,
                    detail={
                        "warehouse_id": batch.warehouse_id,
                        "batch_no": batch.batch_no,
                        "sku_id": batch.sku_id,
                        "qty": str(qty),
                        "ref_type": ref_type,
                        "ref_id": ref_id,
                        "remark": remark,
                    },
                )
                db.session.commit()
            else:
                db.session.flush()
            return FefoSlice(
                batch_id=batch.id,
                batch_no=batch.batch_no,
                qty=qty,
                cost_price=Decimal(batch.purchase_price or Decimal("0")),
                expire_date=batch.expire_date,
            )
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def lock_batch(
        self,
        *,
        batch_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.QUALITY_HOLD.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
        commit: bool = True,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        try:
            if Decimal(qty) <= Decimal("0"):
                raise BusinessError("锁定数量必须大于 0")
            norm_ref = (ref_type or "").strip().upper() or InventoryRefType.QUALITY_HOLD.value
            if norm_ref == InventoryRefType.ORDER.value:
                raise BusinessError("批次锁定仅用于质检/待复核冻结，不可用于销售订单预占")
            ref_type = norm_ref

            idem_key = ""
            is_explicit_idem = False
            lock_request_fingerprint: str | None = None
            if commit:
                idem_key, is_explicit_idem, lock_request_fingerprint, replay = (
                    self._check_batch_op_idempotency(
                        biz_type="inventory_batch_lock",
                        explicit_key_raw=idempotency_key,
                        fingerprint_payload={
                            "batch_id": batch_id,
                            "qty": qty,
                            "ref_type": ref_type,
                            "ref_id": ref_id,
                            "remark": remark,
                        },
                        conflict_label="批次锁定",
                    )
                )
                if replay is not None:
                    return replay

            if db.engine.dialect.name == "sqlite":
                db.session.execute(
                    update(InventoryBatch)
                    .where(
                        InventoryBatch.id == batch_id,
                        InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    )
                    .values(updated_at=InventoryBatch.updated_at)
                    .execution_options(synchronize_session=False)
                )
            batch = db.session.scalars(
                select(InventoryBatch)
                .where(
                    InventoryBatch.id == batch_id,
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                raise NotFoundError("库存批次不存在")
            if Decimal(batch.available_qty) < qty:
                raise StockShortageError("批次可用库存不足，无法锁定")
            before_avail = Decimal(batch.available_qty)
            stock_snapshot = Decimal(batch.stock_qty)
            batch.available_qty = before_avail - qty
            batch.locked_qty = Decimal(batch.locked_qty) + qty
            lock_note = f"锁定 {qty}（可用 {before_avail} -> {batch.available_qty}）"
            full_remark = f"{remark}；{lock_note}" if remark else lock_note
            db.session.add(
                InventoryLog(
                    warehouse_id=batch.warehouse_id,
                    batch_id=batch.id,
                    sku_id=batch.sku_id,
                    before_qty=stock_snapshot,
                    change_qty=Decimal("0.0000"),
                    after_qty=stock_snapshot,
                    type=InventoryLogType.LOCK.value,
                    ref_type=ref_type[:20],
                    ref_id=ref_id,
                    operator_id=operator_id,
                    remark=full_remark[:255],
                )
            )
            AuthService.record_audit(
                operator_id=operator_id,
                module="inventory",
                action="lock",
                biz_id=batch.id,
                detail={"batch_no": batch.batch_no, "qty": str(qty), "remark": remark},
            )
            result = batch.to_dict()
            if commit:
                IdempotencyService.record_key(
                    biz_type="inventory_batch_lock",
                    effective_key=idem_key,
                    biz_id=batch.id,
                    is_explicit=is_explicit_idem,
                    conflict_label="批次锁定幂等键",
                    request_fingerprint=lock_request_fingerprint,
                    response_data=result,
                )
                db.session.commit()
            else:
                db.session.flush()
            return result
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def unlock_batch(
        self,
        *,
        batch_id: int,
        qty: Decimal,
        ref_type: str = InventoryRefType.QUALITY_HOLD.value,
        ref_id: int | None = None,
        operator_id: int | None = None,
        remark: str = "",
        commit: bool = True,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        try:
            if Decimal(qty) <= Decimal("0"):
                raise BusinessError("解锁数量必须大于 0")
            norm_ref = (ref_type or "").strip().upper() or InventoryRefType.QUALITY_HOLD.value
            if norm_ref == InventoryRefType.ORDER.value:
                raise BusinessError("批次解锁仅用于质检/待复核冻结解除，不可关联销售订单预占")
            ref_type = norm_ref

            idem_key = ""
            is_explicit_idem = False
            unlock_request_fingerprint: str | None = None
            if commit:
                idem_key, is_explicit_idem, unlock_request_fingerprint, replay = (
                    self._check_batch_op_idempotency(
                        biz_type="inventory_batch_unlock",
                        explicit_key_raw=idempotency_key,
                        fingerprint_payload={
                            "batch_id": batch_id,
                            "qty": qty,
                            "ref_type": ref_type,
                            "ref_id": ref_id,
                            "remark": remark,
                        },
                        conflict_label="批次解锁",
                    )
                )
                if replay is not None:
                    return replay

            if db.engine.dialect.name == "sqlite":
                db.session.execute(
                    update(InventoryBatch)
                    .where(
                        InventoryBatch.id == batch_id,
                        InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    )
                    .values(updated_at=InventoryBatch.updated_at)
                    .execution_options(synchronize_session=False)
                )
            batch = db.session.scalars(
                select(InventoryBatch)
                .where(
                    InventoryBatch.id == batch_id,
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                raise NotFoundError("库存批次不存在")
            if Decimal(batch.locked_qty) < qty:
                raise BusinessError("解锁数量超过当前锁定数量")
            if is_quarantine_batch_no(batch.batch_no):
                raise BusinessError("次品/过期隔离批次禁止直接解锁为可售库存，请走报废或处置流程")
            if batch.expire_date is not None and batch.expire_date < today_business():
                raise BusinessError(f"该批次已过期（{batch.expire_date}），禁止解锁为可售库存")
            before_avail = Decimal(batch.available_qty)
            stock_snapshot = Decimal(batch.stock_qty)
            if before_avail + qty > stock_snapshot:
                raise BusinessError("解锁后可用库存将超过账面总库存，请核对批次库存")
            batch.locked_qty = Decimal(batch.locked_qty) - qty
            batch.available_qty = before_avail + qty
            unlock_note = f"解锁 {qty}（可用 {before_avail} -> {batch.available_qty}）"
            full_remark = f"{remark}；{unlock_note}" if remark else unlock_note
            db.session.add(
                InventoryLog(
                    warehouse_id=batch.warehouse_id,
                    batch_id=batch.id,
                    sku_id=batch.sku_id,
                    before_qty=stock_snapshot,
                    change_qty=Decimal("0.0000"),
                    after_qty=stock_snapshot,
                    type=InventoryLogType.UNLOCK.value,
                    ref_type=ref_type[:20],
                    ref_id=ref_id,
                    operator_id=operator_id,
                    remark=full_remark[:255],
                )
            )
            AuthService.record_audit(
                operator_id=operator_id,
                module="inventory",
                action="unlock",
                biz_id=batch.id,
                detail={"batch_no": batch.batch_no, "qty": str(qty), "remark": remark},
            )
            result = batch.to_dict()
            if commit:
                IdempotencyService.record_key(
                    biz_type="inventory_batch_unlock",
                    effective_key=idem_key,
                    biz_id=batch.id,
                    is_explicit=is_explicit_idem,
                    conflict_label="批次解锁幂等键",
                    request_fingerprint=unlock_request_fingerprint,
                    response_data=result,
                )
                db.session.commit()
            else:
                db.session.flush()
            return result
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def scrap_batch(
        self,
        *,
        batch_id: int,
        qty: Decimal,
        reason: str = "",
        from_locked: bool = False,
        operator_id: int | None = None,
        commit: bool = True,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Write off stock from a batch (expired / quarantine / damaged).

        By default consumes sellable quantity first, then locked (quarantined) quantity;
        when `from_locked=True`, consumes locked/quarantined quantity first.
        """
        try:
            if qty <= 0:
                raise BusinessError("报废数量必须大于 0")

            idem_key = ""
            is_explicit_idem = False
            scrap_request_fingerprint: str | None = None
            if commit:
                idem_key, is_explicit_idem, scrap_request_fingerprint, replay = (
                    self._check_batch_op_idempotency(
                        biz_type="inventory_batch_scrap",
                        explicit_key_raw=idempotency_key,
                        fingerprint_payload={
                            "batch_id": batch_id,
                            "qty": qty,
                            "reason": reason,
                            "from_locked": bool(from_locked),
                        },
                        conflict_label="批次报废",
                    )
                )
                if replay is not None:
                    return replay

            if db.engine.dialect.name == "sqlite":
                db.session.execute(
                    update(InventoryBatch)
                    .where(
                        InventoryBatch.id == batch_id,
                        InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    )
                    .values(updated_at=InventoryBatch.updated_at)
                    .execution_options(synchronize_session=False)
                )
            batch = db.session.scalars(
                select(InventoryBatch)
                .where(
                    InventoryBatch.id == batch_id,
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                raise NotFoundError("库存批次不存在")

            available = Decimal(batch.available_qty)
            locked = Decimal(batch.locked_qty)
            if available + locked < qty:
                raise StockShortageError(
                    f"批次可报废数量不足：可用 {self._fmt_qty(available)}，锁定 {self._fmt_qty(locked)}，"
                    f"本次需报废 {self._fmt_qty(qty)}"
                )

            if from_locked:
                take_locked = min(locked, qty)
                take_available = qty - take_locked
            else:
                take_available = min(available, qty)
                take_locked = qty - take_available
            before_stock = Decimal(batch.stock_qty)
            batch.available_qty = available - take_available
            batch.locked_qty = locked - take_locked
            batch.stock_qty = before_stock - qty

            db.session.add(
                InventoryLog(
                    warehouse_id=batch.warehouse_id,
                    batch_id=batch.id,
                    sku_id=batch.sku_id,
                    before_qty=before_stock,
                    change_qty=-qty,
                    after_qty=batch.stock_qty,
                    type=InventoryLogType.OUT.value,
                    ref_type=InventoryRefType.SCRAP.value,
                    ref_id=batch.id,
                    operator_id=operator_id,
                    remark=(reason or "报废出库")[:255],
                )
            )
            result = batch.to_dict()
            if commit:
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="inventory",
                    action="scrap",
                    biz_id=batch.id,
                    detail={
                        "batch_no": batch.batch_no,
                        "qty": str(qty),
                        "from_available": str(take_available),
                        "from_locked": str(take_locked),
                        "reason": reason,
                    },
                )
                IdempotencyService.record_key(
                    biz_type="inventory_batch_scrap",
                    effective_key=idem_key,
                    biz_id=batch.id,
                    is_explicit=is_explicit_idem,
                    conflict_label="批次报废幂等键",
                    request_fingerprint=scrap_request_fingerprint,
                    response_data=result,
                )
                db.session.commit()
            else:
                db.session.flush()
            return result
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def return_to_supplier_outbound(
        self,
        *,
        batch_id: int,
        qty: Decimal,
        return_no: str = "",
        ref_id: int | None = None,
        reason: str = "",
        operator_id: int | None = None,
        commit: bool = False,
        record_audit: bool = True,
    ) -> dict[str, Any]:
        """退供应商出库：从指定批次扣减实物库存（次品隔离锁定量优先，其次可售量）。

        与报废一致，available+locked 均为实物库存；隔离批次 available=0、locked>0，
        因此必须允许消耗 locked。行锁 + 总量校验，不足抛 StockShortageError 整事务回滚，
        不允许负库存。写 OUT 流水，ref_type=PURCHASE_RETURN。
        """
        try:
            if qty <= 0:
                raise BusinessError("退供出库数量必须大于 0")
            if db.engine.dialect.name == "sqlite":
                db.session.execute(
                    update(InventoryBatch)
                    .where(
                        InventoryBatch.id == batch_id,
                        InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    )
                    .values(updated_at=InventoryBatch.updated_at)
                    .execution_options(synchronize_session=False)
                )
            batch = db.session.scalars(
                select(InventoryBatch)
                .where(
                    InventoryBatch.id == batch_id,
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                raise NotFoundError("库存批次不存在")

            available = Decimal(batch.available_qty)
            locked = Decimal(batch.locked_qty)
            if available + locked < qty:
                raise StockShortageError(
                    f"批次可退库存不足：可用 {self._fmt_qty(available)}，锁定 {self._fmt_qty(locked)}，"
                    f"本次退供 {self._fmt_qty(qty)}"
                )

            # 退供多为质检问题货（已隔离锁定），优先消耗 locked，不足再动可售量。
            take_locked = min(locked, qty)
            take_available = qty - take_locked
            before_stock = Decimal(batch.stock_qty)
            batch.locked_qty = locked - take_locked
            batch.available_qty = available - take_available
            batch.stock_qty = before_stock - qty

            db.session.add(
                InventoryLog(
                    warehouse_id=batch.warehouse_id,
                    batch_id=batch.id,
                    sku_id=batch.sku_id,
                    before_qty=before_stock,
                    change_qty=-qty,
                    after_qty=batch.stock_qty,
                    type=InventoryLogType.OUT.value,
                    inbound_no=return_no or "",
                    ref_type=InventoryRefType.PURCHASE_RETURN.value,
                    ref_id=ref_id or batch.id,
                    operator_id=operator_id,
                    remark=(reason or "退供应商出库")[:255],
                )
            )
            if record_audit:
                # 单独调用（无退供单上下文）时保留单条审计；退供单整单出库由
                # PurchaseReturnService.ship_return 汇总写一条含批次列表的审计，避免逐行重复。
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="purchase",
                    action="return_ship",
                    biz_id=ref_id or batch.id,
                    detail={
                        "return_no": return_no,
                        "batch_no": batch.batch_no,
                        "qty": str(qty),
                        "from_available": str(take_available),
                        "from_locked": str(take_locked),
                        "reason": reason,
                    },
                )
            if commit:
                db.session.commit()
            else:
                db.session.flush()
            return batch.to_dict()
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def reverse_sample_outbound(
        self,
        *,
        sample_id: int,
        operator_id: int | None = None,
        commit: bool = False,
    ) -> Decimal:
        """Idempotently return stock deducted for a cancelled sample order back to the original batches."""
        try:
            logs = db.session.scalars(
                select(InventoryLog).where(
                    InventoryLog.ref_type == InventoryRefType.SAMPLE.value,
                    InventoryLog.ref_id == sample_id,
                    InventoryLog.type.in_((InventoryLogType.OUT.value, InventoryLogType.IN.value)),
                )
            ).all()
            out_by_batch: dict[int, Decimal] = defaultdict(Decimal)
            in_by_batch: dict[int, Decimal] = defaultdict(Decimal)
            log_batch_ids: set[int] = set()
            for log in logs:
                if log.batch_id is None:
                    continue
                bid = int(log.batch_id)
                log_batch_ids.add(bid)
                if log.type == InventoryLogType.OUT.value:
                    out_by_batch[bid] += abs(Decimal(log.change_qty))
                elif log.type == InventoryLogType.IN.value:
                    in_by_batch[bid] += abs(Decimal(log.change_qty))

            if not out_by_batch:
                return Decimal("0.0000")

            # 跨效期取消会把回库 IN 流水记在 `<batch_no>-EXPIRED` 隔离批次上（batch_id 不同于原 OUT 批次），
            # 因此需把对应 `-EXPIRED` 隔离批次上的 IN 回库量归并冲抵回原 OUT 批次，确保重复调用严格幂等。
            batch_meta: dict[int, tuple[int, int, str]] = {}
            if log_batch_ids:
                for bid, wh_id, sku_id, bno in db.session.execute(
                    select(
                        InventoryBatch.id,
                        InventoryBatch.warehouse_id,
                        InventoryBatch.sku_id,
                        InventoryBatch.batch_no,
                    ).where(InventoryBatch.id.in_(log_batch_ids))
                ).all():
                    batch_meta[int(bid)] = (int(wh_id), int(sku_id), str(bno or ""))

            suffix = "EXPIRED"
            max_prefix_len = 64 - len(suffix) - 1
            expired_key_to_orig: dict[tuple[int, int, str], int] = {}
            for orig_bid in sorted(out_by_batch.keys()):
                meta = batch_meta.get(orig_bid)
                if meta is not None:
                    wh_id, sku_id, bno = meta
                    q_bno = f"{bno[:max_prefix_len]}-{suffix}"
                    expired_key_to_orig[(wh_id, sku_id, q_bno)] = orig_bid

            net_by_batch: dict[int, Decimal] = defaultdict(Decimal, out_by_batch)
            unmatched_in: list[tuple[int, Decimal]] = []
            for in_bid, in_qty in sorted(in_by_batch.items()):
                if in_bid in net_by_batch:
                    net_by_batch[in_bid] -= in_qty
                    continue
                meta = batch_meta.get(in_bid)
                orig_bid = expired_key_to_orig.get(meta) if meta is not None else None
                if orig_bid is not None:
                    net_by_batch[orig_bid] -= in_qty
                else:
                    unmatched_in.append((in_bid, in_qty))

            # 兜底：若原批次号变更或存在其他未精确匹配的同仓同 SKU 回库流水，按正余额顺序冲抵
            for in_bid, in_qty in unmatched_in:
                meta = batch_meta.get(in_bid)
                if meta is None:
                    continue
                in_wh, in_sku, _ = meta
                rem = in_qty
                for orig_bid in sorted(net_by_batch.keys()):
                    if rem <= Decimal("0.0000"):
                        break
                    ometa = batch_meta.get(orig_bid)
                    if ometa is None or ometa[0] != in_wh or ometa[1] != in_sku:
                        continue
                    if net_by_batch[orig_bid] > Decimal("0.0000"):
                        take = min(net_by_batch[orig_bid], rem)
                        net_by_batch[orig_bid] -= take
                        rem -= take

            restored = Decimal("0.0000")
            for batch_id, net_qty in sorted(net_by_batch.items()):
                if net_qty <= Decimal("0.0000"):
                    continue
                batch_conds = (
                    InventoryBatch.id == batch_id,
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
                self._sqlite_lock_batches(*batch_conds)
                batch = db.session.scalars(
                    select(InventoryBatch)
                    .where(*batch_conds)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ).first()
                if batch is None:
                    continue
                is_expired = batch.expire_date is not None and batch.expire_date < today_business()
                if is_expired:
                    q_batch_no = f"{batch.batch_no[:max_prefix_len]}-{suffix}"
                    q_conds = (
                        InventoryBatch.warehouse_id == batch.warehouse_id,
                        InventoryBatch.sku_id == batch.sku_id,
                        InventoryBatch.batch_no == q_batch_no,
                        InventoryBatch.deleted_at == DELETED_AT_ZERO,
                    )
                    self._sqlite_lock_batches(*q_conds)
                    target_batch = self.repo.get_batch_by_key(
                        warehouse_id=batch.warehouse_id,
                        sku_id=batch.sku_id,
                        batch_no=q_batch_no,
                        for_update=True,
                    )
                    if target_batch is None:
                        try:
                            with db.session.begin_nested():
                                before_qty = Decimal("0.0000")
                                target_batch = InventoryBatch(
                                    warehouse_id=batch.warehouse_id,
                                    sku_id=batch.sku_id,
                                    inbound_no=batch.inbound_no,
                                    inbound_type=InboundType.TH.value,
                                    batch_no=q_batch_no,
                                    supplier_id=batch.supplier_id,
                                    purchase_order_id=batch.purchase_order_id,
                                    purchase_item_id=batch.purchase_item_id,
                                    production_date=batch.production_date,
                                    expire_date=batch.expire_date,
                                    purchase_price=batch.purchase_price,
                                    stock_qty=net_qty,
                                    available_qty=Decimal("0.0000"),
                                    locked_qty=net_qty,
                                )
                                db.session.add(target_batch)
                                db.session.flush()
                        except IntegrityError as exc:
                            if not _is_duplicate_key_error(exc):
                                raise
                            target_batch = self.repo.get_batch_by_key(
                                warehouse_id=batch.warehouse_id,
                                sku_id=batch.sku_id,
                                batch_no=q_batch_no,
                                for_update=True,
                            )
                            if target_batch is None:
                                raise
                            before_qty = Decimal(target_batch.stock_qty)
                            target_batch.stock_qty = before_qty + net_qty
                            target_batch.locked_qty = Decimal(target_batch.locked_qty) + net_qty
                    else:
                        before_qty = Decimal(target_batch.stock_qty)
                        target_batch.stock_qty = before_qty + net_qty
                        target_batch.locked_qty = Decimal(target_batch.locked_qty) + net_qty
                    db.session.add(
                        InventoryLog(
                            warehouse_id=target_batch.warehouse_id,
                            batch_id=target_batch.id,
                            sku_id=target_batch.sku_id,
                            before_qty=before_qty,
                            change_qty=net_qty,
                            after_qty=target_batch.stock_qty,
                            type=InventoryLogType.IN.value,
                            ref_type=InventoryRefType.SAMPLE.value,
                            ref_id=sample_id,
                            operator_id=operator_id,
                            remark="打样取消原批次已过期，转入隔离锁定(不可售)",
                        )
                    )
                else:
                    before_qty = Decimal(batch.stock_qty)
                    batch.stock_qty = before_qty + net_qty
                    batch.available_qty = Decimal(batch.available_qty) + net_qty
                    db.session.add(
                        InventoryLog(
                            warehouse_id=batch.warehouse_id,
                            batch_id=batch.id,
                            sku_id=batch.sku_id,
                            before_qty=before_qty,
                            change_qty=net_qty,
                            after_qty=batch.stock_qty,
                            type=InventoryLogType.IN.value,
                            ref_type=InventoryRefType.SAMPLE.value,
                            ref_id=sample_id,
                            operator_id=operator_id,
                            remark="打样取消回库",
                        )
                    )
                restored += net_qty
            if commit:
                if restored > Decimal("0.0000"):
                    AuthService.record_audit(
                        operator_id=operator_id,
                        module="inventory",
                        action="reverse_sample_outbound",
                        biz_id=sample_id,
                        detail={
                            "sample_id": sample_id,
                            "restored_qty": str(restored),
                        },
                    )
                db.session.commit()
            else:
                db.session.flush()
            return restored
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def restock_from_return(
        self,
        *,
        batch_id: int,
        qty: Decimal,
        quality_status: QualityStatus,
        return_id: int,
        inbound_no: str = "",
        operator_id: int | None = None,
        commit: bool = False,
    ) -> InventoryBatch:
        """Restock returned goods per `sales_return_item.quality_status` (1/2/3)."""
        try:
            if qty <= Decimal("0.0000"):
                raise BusinessError("退货回库数量必须大于 0")
            self._sqlite_lock_batches(
                InventoryBatch.id == batch_id,
                InventoryBatch.deleted_at == DELETED_AT_ZERO,
            )
            batch = db.session.scalars(
                self.repo.base_query()
                .where(InventoryBatch.id == batch_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).first()
            if batch is None:
                raise NotFoundError("退货关联原批次不存在")

            is_expired = batch.expire_date is not None and batch.expire_date < today_business()

            if quality_status == QualityStatus.GOOD_RESTOCK and not is_expired:
                before_qty = Decimal(batch.stock_qty)
                batch.stock_qty = before_qty + qty
                batch.available_qty = Decimal(batch.available_qty) + qty
                target_batch = batch
                change_qty = qty
                remark = "退货质检良品回库"
            elif quality_status in (
                QualityStatus.DEFECT_QUARANTINE,
                QualityStatus.GOOD_RESTOCK,
                QualityStatus.EXPIRED_QUARANTINE,
            ):
                # Quarantine stock (or expired returned stock) stored in locked_qty so FEFO never picks it up
                expired_quarantine = (
                    quality_status == QualityStatus.EXPIRED_QUARANTINE
                    or (
                        quality_status == QualityStatus.GOOD_RESTOCK and is_expired
                    )
                )
                suffix = "EXPIRED" if expired_quarantine else "DEFECT"
                max_prefix_len = 64 - len(suffix) - 1
                q_batch_no = f"{batch.batch_no[:max_prefix_len]}-{suffix}"
                self._sqlite_lock_batches(
                    InventoryBatch.warehouse_id == batch.warehouse_id,
                    InventoryBatch.sku_id == batch.sku_id,
                    InventoryBatch.batch_no == q_batch_no,
                    InventoryBatch.deleted_at == DELETED_AT_ZERO,
                )
                target_batch = self.repo.get_batch_by_key(
                    warehouse_id=batch.warehouse_id,
                    sku_id=batch.sku_id,
                    batch_no=q_batch_no,
                    for_update=True,
                )
                if target_batch is None:
                    try:
                        with db.session.begin_nested():
                            before_qty = Decimal("0.0000")
                            target_batch = InventoryBatch(
                                warehouse_id=batch.warehouse_id,
                                sku_id=batch.sku_id,
                                inbound_no=inbound_no,
                                inbound_type=InboundType.TH.value,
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
                    except IntegrityError as exc:
                        if not _is_duplicate_key_error(exc):
                            raise
                        target_batch = self.repo.get_batch_by_key(
                            warehouse_id=batch.warehouse_id,
                            sku_id=batch.sku_id,
                            batch_no=q_batch_no,
                            for_update=True,
                        )
                        if target_batch is None:
                            raise
                        before_qty = Decimal(target_batch.stock_qty)
                        target_batch.stock_qty = before_qty + qty
                        target_batch.locked_qty = Decimal(target_batch.locked_qty) + qty
                else:
                    before_qty = Decimal(target_batch.stock_qty)
                    target_batch.stock_qty = before_qty + qty
                    target_batch.locked_qty = Decimal(target_batch.locked_qty) + qty
                change_qty = qty
                remark = (
                    "退货原批次已过期，自动转入隔离锁定(不可售)"
                    if suffix == "EXPIRED"
                    else "退货质检次品隔离(锁定不可售)"
                )
            elif quality_status == QualityStatus.SCRAP:
                # QualityStatus.SCRAP: record audit trail without adding back sellable stock
                target_batch = batch
                before_qty = Decimal(batch.stock_qty)
                change_qty = Decimal("0.0000")
                remark = f"退货报损销毁(数量={qty})"
            else:
                # 未知质量状态（含被绕过 schema 直接传入的非法值）不得静默按报废处理，
                # 否则 actual_qty 已记退货但库存 change_qty=0，造成账实不符。
                raise BusinessError(f"不支持的退货质检状态: {quality_status}")

            db.session.add(
                InventoryLog(
                    warehouse_id=target_batch.warehouse_id,
                    batch_id=target_batch.id,
                    sku_id=target_batch.sku_id,
                    before_qty=before_qty,
                    change_qty=change_qty,
                    after_qty=target_batch.stock_qty,
                    type=InventoryLogType.RETURN.value,
                    inbound_no=inbound_no,
                    ref_type=InventoryRefType.RETURN.value,
                    ref_id=return_id,
                    operator_id=operator_id,
                    remark=remark[:255],
                )
            )
            if commit:
                AuthService.record_audit(
                    operator_id=operator_id,
                    module="inventory",
                    action="restock_from_return",
                    biz_id=target_batch.id,
                    detail={
                        "return_id": return_id,
                        "source_batch_id": batch.id,
                        "target_batch_id": target_batch.id,
                        "target_batch_no": target_batch.batch_no,
                        "qty": str(qty),
                        "change_qty": str(change_qty),
                        "quality_status": int(quality_status),
                        "inbound_no": inbound_no,
                    },
                )
                db.session.commit()
            else:
                db.session.flush()
            return target_batch
        except Exception:
            if commit:
                db.session.rollback()
            raise

    def list_expiry_alerts(
        self,
        *,
        warning_days: int = 90,
        warehouse_id: int | None = None,
    ) -> list[dict[str, Any]]:
        today = today_business()
        batches = self.repo.list_near_expiry_batches(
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
