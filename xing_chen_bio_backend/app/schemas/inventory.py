"""Inventory schemas aligned with `inventory_batch` and `inventory_log`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator

from app.core.constants import InboundType, InventoryRefType
from app.core.exceptions import BusinessError
from app.schemas.base import AppSchema, PaginationQuery
from app.utils.unit_util import normalize_weight_unit


class InboundNoPreviewQuerySchema(AppSchema):
    inbound_type: InboundType = InboundType.CG
    warehouse_id: int = Field(default=0, ge=0)
    biz_date: date | None = None


class InboundNoNextSchema(AppSchema):
    inbound_type: InboundType = InboundType.CG
    warehouse_id: int = Field(default=0, ge=0)
    biz_date: date | None = None


_ALLOWED_MANUAL_FEFO_REF_TYPES = frozenset(
    {"MANUAL", "OTHER", "ADJUST", "PRODUCTION", "TRANSFER", "SCRAP"}
)


class BatchInboundSchema(AppSchema):
    warehouse_id: int = Field(..., gt=0)
    sku_id: int
    inbound_type: InboundType = InboundType.CG
    inbound_no: str = Field(default="", max_length=64)
    batch_no: str = Field(default="", max_length=64)
    supplier_id: int
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    purchase_price: Decimal = Field(default=Decimal("0.0000"), ge=0, max_digits=14, decimal_places=4)
    purchase_order_id: int | None = None
    purchase_item_id: int | None = None
    tracking_no: str = Field(default="", max_length=64)
    goods_name: str = Field(default="", max_length=255)
    spec: str = Field(default="", max_length=100)
    weight: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=4)
    weight_unit: str = Field(
        default="kg",
        max_length=10,
        description="货物重量单位（kg 或 g，默认 kg；后端权威换算为 kg）",
    )
    production_date: date | None = None
    expire_date: date | None = None
    biz_date: date | None = None
    ref_type: str = Field(default="", max_length=20)
    ref_id: int | None = None
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止重试重复入库")
    remark: str = Field(default="", max_length=255)

    @field_validator("weight_unit")
    @classmethod
    def _validate_weight_unit(cls, value: str) -> str:
        try:
            return normalize_weight_unit(value)
        except BusinessError as exc:
            raise ValueError(exc.message) from exc


class BatchInboundLineInput(AppSchema):
    sku_id: int
    supplier_id: int
    batch_no: str = Field(default="", max_length=64)
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    purchase_price: Decimal = Field(default=Decimal("0.0000"), ge=0, max_digits=14, decimal_places=4)
    production_date: date | None = None
    expire_date: date | None = None
    remark: str = Field(default="", max_length=255)


class BatchInboundBatchSchema(AppSchema):
    warehouse_id: int = Field(..., gt=0)
    inbound_type: InboundType = InboundType.CG
    inbound_no: str = Field(default="", max_length=64)
    biz_date: date | None = None
    ref_type: str = Field(default="", max_length=20)
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止批量入库重试")
    remark: str = Field(default="", max_length=500)
    items: list[BatchInboundLineInput] = Field(..., min_length=1)


class FefoDeductSchema(AppSchema):
    warehouse_id: int = Field(..., gt=0)
    sku_id: int
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    ref_type: str = Field(default="MANUAL", max_length=20)
    ref_id: int | None = None
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止重试重复扣减库存")
    remark: str = Field(default="", max_length=255)

    @field_validator("ref_type")
    @classmethod
    def _validate_manual_ref_type(cls, value: str) -> str:
        cleaned = (value or "").strip().upper() or "MANUAL"
        if cleaned not in _ALLOWED_MANUAL_FEFO_REF_TYPES:
            raise ValueError(
                f"手工 FEFO 扣减不支持 ref_type={cleaned}，"
                f"仅允许 {', '.join(sorted(_ALLOWED_MANUAL_FEFO_REF_TYPES))}"
            )
        return cleaned


class BatchLockSchema(AppSchema):
    batch_id: int
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    ref_type: str = Field(default=InventoryRefType.QUALITY_HOLD.value, max_length=20)
    ref_id: int | None = None
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止重试重复锁定/解锁")
    remark: str = Field(default="", max_length=255)

    @field_validator("ref_type")
    @classmethod
    def _reject_order_reservation(cls, value: str) -> str:
        cleaned = (value or "").strip().upper() or InventoryRefType.QUALITY_HOLD.value
        if cleaned == InventoryRefType.ORDER.value:
            raise ValueError("批次锁定仅用于质检/待复核冻结，不可用于销售订单预占")
        return cleaned


class BatchScrapSchema(AppSchema):
    batch_id: int
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    reason: str = Field(default="", max_length=200)
    from_locked: bool = Field(default=False, description="是否优先从锁定/隔离库存报废")
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止重试重复报废")


class ExpiryAlertQuerySchema(PaginationQuery):
    warehouse_id: int | None = None
    warning_days: int = Field(default=90, ge=1, le=730)
