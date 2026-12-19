"""Purchase schemas aligned with `purchase_order` and `purchase_order_item`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, model_validator

from app.schemas.base import AppSchema, PaginationQuery


class PurchaseOrderItemInput(AppSchema):
    sku_id: int
    quote_id: int | None = None
    quantity: Decimal = Field(..., gt=0)
    unit_price: Decimal | None = Field(default=None, ge=0)
    total_price: Decimal | None = Field(default=None, ge=0)
    remark: str = ""

    @model_validator(mode="after")
    def _require_price(self) -> "PurchaseOrderItemInput":
        if self.total_price is None and self.unit_price is None:
            raise ValueError("采购总价或采购单价至少填写一项")
        return self


class PurchaseOrderCreateSchema(AppSchema):
    supplier_id: int
    warehouse_id: int = Field(..., gt=0, description="目标入库仓库（必填）")
    shipping_fee: Decimal = Field(default=Decimal("0.00"), ge=0)
    expect_arrive_date: date | None = None
    remark: str = ""
    items: list[PurchaseOrderItemInput] = Field(..., min_length=1)


class PurchaseOrderUpdateSchema(AppSchema):
    warehouse_id: int | None = Field(default=None, gt=0)
    shipping_fee: Decimal | None = Field(default=None, ge=0)
    expect_arrive_date: date | None = None
    remark: str | None = None


class PurchaseOrderQuerySchema(PaginationQuery):
    supplier_id: int | None = None
    warehouse_id: int | None = None
    employee_id: int | None = None
    status: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    overdue_only: bool = False


class PurchaseReceiveItemInput(AppSchema):
    purchase_item_id: int
    inbound_qty: Decimal = Field(..., gt=0)
    batch_no: str = Field(default="", max_length=64, description="原料批次号（留空默认使用自动生成的入库单号）")
    goods_name: str = Field(..., min_length=1, max_length=255, description="货物名称（必填）")
    spec: str = Field(..., min_length=1, max_length=100, description="货物规格（必填）")
    weight: Decimal = Field(..., gt=0, description="货物重量（必填）")
    production_date: date | None = None
    expire_date: date | None = None

    @model_validator(mode="after")
    def _check_dates(self) -> "PurchaseReceiveItemInput":
        if self.production_date and self.expire_date and self.production_date > self.expire_date:
            raise ValueError("生产日期不能晚于保质期到期日")
        return self


class PurchaseReceiveSchema(AppSchema):
    tracking_no: str = Field(..., min_length=1, max_length=64, description="物流单号（必填）")
    items: list[PurchaseReceiveItemInput] = Field(..., min_length=1)
    biz_date: date | None = None
    remark: str = ""
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防前端超时重试导致重复入库")
