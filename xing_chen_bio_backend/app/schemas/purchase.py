"""Purchase schemas aligned with `purchase_order` and `purchase_order_item`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.core.constants import (
    ClaimSettleMethod,
    SupplierClaimStatus,
    SupplierClaimType,
)
from app.core.exceptions import BusinessError
from app.schemas.base import AppSchema, PaginationQuery
from app.utils.unit_util import normalize_weight_unit


class PurchaseOrderItemInput(AppSchema):
    sku_id: int
    quote_id: int | None = None
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    unit: str = Field(
        default="",
        max_length=20,
        description="采购录入单位（如 mg/g/kg/t/ml/L 或 SKU 辅助单位，后端权威换算为基准单位入库）",
    )
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=4)
    total_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    remark: str = ""

    @model_validator(mode="after")
    def _require_price(self) -> "PurchaseOrderItemInput":
        if self.total_price is None and self.unit_price is None and self.quote_id is None:
            raise ValueError("采购总价、采购单价或有效供应商报价(quote_id)至少提供一项")
        return self


class PurchaseOrderCreateSchema(AppSchema):
    supplier_id: int
    warehouse_id: int = Field(..., gt=0, description="目标入库仓库（必填）")
    shipping_fee: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)
    expect_arrive_date: date | None = None
    remark: str = ""
    contract_id: int | None = Field(
        default=None, ge=1, description="关联采购合同ID（可选，关联后自动推进合同至执行中）"
    )
    items: list[PurchaseOrderItemInput] = Field(..., min_length=1)


class PurchaseOrderUpdateSchema(AppSchema):
    warehouse_id: int | None = Field(default=None, gt=0)
    shipping_fee: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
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

    @model_validator(mode="after")
    def _validate_date_range(self) -> "PurchaseOrderQuerySchema":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class PurchaseReceiveItemInput(AppSchema):
    purchase_item_id: int
    inbound_qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    batch_no: str = Field(default="", max_length=64, description="原料批次号（留空默认使用自动生成的入库单号）")
    goods_name: str = Field(..., min_length=1, max_length=255, description="货物名称（必填）")
    spec: str = Field(..., min_length=1, max_length=100, description="货物规格（必填）")
    weight: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4, description="货物重量（必填）")
    weight_unit: str = Field(
        default="kg",
        max_length=10,
        description="货物重量单位（kg 或 g，默认 kg；后端权威换算为 kg 入库）",
    )
    production_date: date | None = None
    expire_date: date | None = None

    @field_validator("weight_unit")
    @classmethod
    def _validate_weight_unit(cls, value: str) -> str:
        try:
            return normalize_weight_unit(value)
        except BusinessError as exc:
            raise ValueError(exc.message) from exc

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


# ---------------------------------------------------------------------------
# 退供应商
# ---------------------------------------------------------------------------


class PurchaseReturnItemInput(AppSchema):
    sku_id: int
    batch_id: int = Field(..., gt=0, description="退回出库的库存批次（次品隔离/良品批次）")
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    unit: str = Field(default="", max_length=20, description="录入单位，留空按批次基准单位")
    purchase_item_id: int | None = None
    reason: str = Field(default="", max_length=255)


class PurchaseReturnCreateSchema(AppSchema):
    supplier_id: int
    warehouse_id: int = Field(..., gt=0)
    purchase_order_id: int | None = None
    return_reason: str = Field(default="", max_length=500)
    remark: str = Field(default="", max_length=500)
    items: list[PurchaseReturnItemInput] = Field(..., min_length=1)


class PurchaseReturnQuerySchema(PaginationQuery):
    supplier_id: int | None = None
    warehouse_id: int | None = None
    status: str | None = None
    purchase_order_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    keyword: str = ""

    @model_validator(mode="after")
    def _validate_date_range(self) -> "PurchaseReturnQuerySchema":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class PurchaseReturnRejectSchema(AppSchema):
    reason: str = Field(..., min_length=1, max_length=500, description="驳回原因（必填）")


class PurchaseReturnShipSchema(AppSchema):
    logistics_company: str = Field(default="", max_length=64)
    tracking_no: str = Field(default="", max_length=64)
    remark: str = Field(default="", max_length=500)


class PurchaseReturnReceiveSchema(AppSchema):
    receive_remark: str = Field(default="", max_length=255)


# ---------------------------------------------------------------------------
# 供应商索赔 / 扣款
# ---------------------------------------------------------------------------


class SupplierClaimCreateSchema(AppSchema):
    supplier_id: int
    claim_type: SupplierClaimType = SupplierClaimType.DEDUCT
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    reason: str = Field(default="", max_length=500)
    purchase_return_id: int | None = None
    purchase_order_id: int | None = None
    remark: str = Field(default="", max_length=500)


class SupplierClaimQuerySchema(PaginationQuery):
    supplier_id: int | None = None
    status: SupplierClaimStatus | None = None
    claim_type: SupplierClaimType | None = None
    purchase_return_id: int | None = None
    purchase_order_id: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    keyword: str = ""

    @model_validator(mode="after")
    def _validate_date_range(self) -> "SupplierClaimQuerySchema":
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class SupplierClaimSettleSchema(AppSchema):
    amount: Decimal = Field(..., gt=0, max_digits=14, decimal_places=2)
    method: ClaimSettleMethod = ClaimSettleMethod.PURCHASE_DEDUCT
    ref_no: str = Field(default="", max_length=64, description="关联采购单号/对账单号/收款凭证号")
    remark: str = Field(default="", max_length=255)
    idempotency_key: str = Field(default="", max_length=64, description="核销幂等键，网络重试/双击时复用")
