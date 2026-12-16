"""Inventory schemas aligned with `inventory_batch` and `inventory_log`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field

from app.core.constants import InboundType, InventoryRefType
from app.schemas.base import AppSchema, PaginationQuery


class InboundNoPreviewQuerySchema(AppSchema):
    inbound_type: InboundType = InboundType.CG
    warehouse_id: int = Field(default=0, ge=0)
    biz_date: date | None = None


class InboundNoNextSchema(AppSchema):
    inbound_type: InboundType = InboundType.CG
    warehouse_id: int = Field(default=0, ge=0)
    biz_date: date | None = None


class BatchInboundSchema(AppSchema):
    warehouse_id: int = Field(..., ge=0)
    sku_id: int
    inbound_type: InboundType = InboundType.CG
    inbound_no: str = Field(default="", max_length=64)
    batch_no: str = Field(default="", max_length=64)
    supplier_id: int
    qty: Decimal = Field(..., gt=0)
    purchase_price: Decimal = Field(default=Decimal("0.0000"), ge=0)
    purchase_order_id: int | None = None
    purchase_item_id: int | None = None
    tracking_no: str = Field(default="", max_length=64)
    goods_name: str = Field(default="", max_length=255)
    spec: str = Field(default="", max_length=100)
    weight: Decimal | None = Field(default=None, gt=0)
    production_date: date | None = None
    expire_date: date | None = None
    biz_date: date | None = None
    ref_type: str = InventoryRefType.PURCHASE.value
    ref_id: int | None = None
    remark: str = ""


class BatchInboundLineInput(AppSchema):
    sku_id: int
    supplier_id: int
    batch_no: str = Field(default="", max_length=64)
    qty: Decimal = Field(..., gt=0)
    purchase_price: Decimal = Field(default=Decimal("0.0000"), ge=0)
    production_date: date | None = None
    expire_date: date | None = None
    remark: str = Field(default="", max_length=255)


class BatchInboundBatchSchema(AppSchema):
    warehouse_id: int = Field(..., ge=0)
    inbound_type: InboundType = InboundType.CG
    inbound_no: str = Field(default="", max_length=64)
    biz_date: date | None = None
    ref_type: str = InventoryRefType.PURCHASE.value
    remark: str = Field(default="", max_length=500)
    items: list[BatchInboundLineInput] = Field(..., min_length=1)


class FefoDeductSchema(AppSchema):
    warehouse_id: int = Field(..., ge=0)
    sku_id: int
    qty: Decimal = Field(..., gt=0)
    ref_type: str = InventoryRefType.ORDER.value
    ref_id: int | None = None
    remark: str = ""


class BatchLockSchema(AppSchema):
    batch_id: int
    qty: Decimal = Field(..., gt=0)
    ref_type: str = InventoryRefType.ORDER.value
    ref_id: int | None = None
    remark: str = ""


class BatchScrapSchema(AppSchema):
    batch_id: int
    qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    reason: str = Field(default="", max_length=200)


class ExpiryAlertQuerySchema(PaginationQuery):
    warehouse_id: int | None = None
    warning_days: int = Field(default=90, ge=1, le=730)
