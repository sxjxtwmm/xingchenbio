"""Inventory schemas aligned with `inventory_batch` and `inventory_log`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field

from app.core.constants import InventoryRefType
from app.schemas.base import AppSchema, PaginationQuery


class BatchInboundSchema(AppSchema):
    warehouse_id: int = Field(..., ge=0)
    sku_id: int
    batch_no: str = Field(..., min_length=1, max_length=64)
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
    ref_type: str = InventoryRefType.PURCHASE.value
    ref_id: int | None = None
    remark: str = ""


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


class ExpiryAlertQuerySchema(PaginationQuery):
    warehouse_id: int | None = None
    warning_days: int = Field(default=90, ge=1, le=730)
