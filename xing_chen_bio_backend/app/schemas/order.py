"""Order, fulfillment, and finance schemas (create, update, query, and state transitions)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.core.constants import (
    DeliveryType,
    LogisticsCompany,
    OrderStatus,
    OrderType,
    QualityStatus,
    ReturnStatus,
    ReturnType,
    SampleStatus,
)
from app.schemas.base import AppSchema, PaginationQuery


# --- Order ---


class OrderItemInput(AppSchema):
    sku_id: int
    quantity: Decimal = Field(..., gt=0)
    unit_price: Decimal | None = Field(default=None, ge=0)
    markup_amount: Decimal | None = Field(
        default=None,
        description="加价金额（当未直接传 unit_price 时，系统自动按 实时成本快照 + 加价金额 计算成交单价）",
    )
    manual_cost_price: Decimal | None = Field(
        default=None,
        ge=0,
        description="仅当系统暂无批次/报价/历史采购成本时，允许兜底录入成本快照",
    )

    @model_validator(mode="after")
    def _validate_price_or_markup(self) -> OrderItemInput:
        if self.unit_price is None and self.markup_amount is None:
            raise ValueError("unit_price（成交单价）与 markup_amount（加价金额）至少填写一项")
        return self


class OrderCreateSchema(AppSchema):
    shop_id: int
    platform_order_no: str = ""
    order_type: OrderType = OrderType.NORMAL
    customer_id: int = Field(..., ge=1, description="客户ID（必填）")
    employee_id: int | None = None
    consignee: str = ""
    consignee_phone: str = ""
    consignee_address: str = ""
    is_exclude_stat: int = Field(default=0, ge=0, le=1)
    remark: str = ""
    items: list[OrderItemInput] = Field(..., min_length=1)


class OrderUpdateSchema(AppSchema):
    platform_order_no: str | None = None
    consignee: str | None = None
    consignee_phone: str | None = None
    consignee_address: str | None = None
    remark: str | None = None


class SalesAssignSchema(AppSchema):
    employee_id: int
    reason: str = ""


ORDER_DEFAULT_PAGE_SIZE = 10
ORDER_PAGE_SIZE_OPTIONS = (10, 20, 50, 100)


class OrderQuerySchema(PaginationQuery):
    page_size: int = Field(
        default=ORDER_DEFAULT_PAGE_SIZE,
        description="每页显示条数，默认 10，可选 10 / 20 / 50 / 100",
    )
    shop_id: int | None = None
    customer_id: int | None = None
    employee_id: int | None = None
    order_status: OrderStatus | None = None
    start_date: date | None = None
    end_date: date | None = None
    include_brush: bool = False

    @field_validator("page_size")
    @classmethod
    def _validate_page_size(cls, value: int) -> int:
        if value not in ORDER_PAGE_SIZE_OPTIONS:
            raise ValueError("page_size 仅支持 10、20、50、100")
        return value


# --- Delivery ---


class DeliveryItemInput(AppSchema):
    order_item_id: int
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    drop_ship_cost_price: Decimal = Field(default=Decimal("0.0000"), ge=0)
    remark: str = ""


class DeliveryCreateSchema(AppSchema):
    order_id: int
    warehouse_id: int = Field(default=0, ge=0)
    delivery_type: DeliveryType = DeliveryType.SELF
    supplier_id: int | None = None
    logistics_company: LogisticsCompany = Field(..., description="物流公司（必填）")
    tracking_no: str = ""
    shipping_cost: Decimal = Field(..., ge=0, description="物流成本（必填）")
    remark: str = ""
    items: list[DeliveryItemInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_drop_ship(self) -> DeliveryCreateSchema:
        if self.delivery_type == DeliveryType.DROP_SHIP and self.supplier_id is None:
            raise ValueError("供应商代发 (DROP_SHIP) 时必须填写 supplier_id")
        if self.delivery_type == DeliveryType.SELF and self.warehouse_id <= 0:
            raise ValueError("自仓发货 (SELF) 时必须选择出库仓库")
        return self


class DeliveryQuerySchema(PaginationQuery):
    order_id: int | None = None
    shop_id: int | None = None
    warehouse_id: int | None = None
    delivery_type: str | None = None
    status: str | None = None


# --- Sales Return ---


class SalesReturnItemInput(AppSchema):
    order_item_id: int
    batch_id: int | None = None
    return_qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    return_type: ReturnType = ReturnType.RETURN_AND_REFUND
    quality_status: QualityStatus = QualityStatus.GOOD_RESTOCK


class SalesReturnCreateSchema(AppSchema):
    order_id: int
    warehouse_id: int = Field(default=0, ge=0)
    logistics_company: str = ""
    tracking_no: str = ""
    return_reason: str = ""
    remark: str = ""
    items: list[SalesReturnItemInput] = Field(..., min_length=1)


class SalesReturnStatusUpdateSchema(AppSchema):
    status: ReturnStatus
    remark: str | None = None


class SalesReturnQuerySchema(PaginationQuery):
    order_id: int | None = None
    customer_id: int | None = None
    status: str | None = None


# --- Sample ---


class SampleItemInput(AppSchema):
    sku_id: int
    quantity: Decimal = Field(..., gt=0)
    batch_id: int | None = None


class SampleOrderCreateSchema(AppSchema):
    shop_id: int
    customer_id: int
    warehouse_id: int = Field(default=0, ge=0)
    employee_id: int | None = None
    consignee: str = ""
    consignee_phone: str = ""
    consignee_address: str = ""
    sample_fee: Decimal = Field(default=Decimal("0.00"), ge=0)
    shipping_fee: Decimal = Field(default=Decimal("0.00"), ge=0)
    logistics_company: str = ""
    tracking_no: str = ""
    remark: str = ""
    items: list[SampleItemInput] = Field(..., min_length=1)


class SampleStatusUpdateSchema(AppSchema):
    status: SampleStatus
    logistics_company: str | None = None
    tracking_no: str | None = None
    remark: str | None = None


class SampleQuerySchema(PaginationQuery):
    customer_id: int | None = None
    shop_id: int | None = None
    employee_id: int | None = None
    status: str | None = None


# --- Finance ---


class PaymentCreateSchema(AppSchema):
    order_id: int
    pay_amount: Decimal = Field(..., gt=0)
    pay_method: str = "bank_transfer"
    third_party_no: str = ""
    remark: str = ""


class PaymentQuerySchema(PaginationQuery):
    order_id: int | None = None
    status: int | None = None


class RefundCreateSchema(AppSchema):
    order_id: int
    return_id: int | None = None
    refund_amount: Decimal = Field(..., gt=0)
    refund_method: str = "bank_transfer"
    third_party_no: str = ""
    remark: str = ""


class RefundQuerySchema(PaginationQuery):
    order_id: int | None = None
    return_id: int | None = None
    status: str | None = None


class BrushCostCreateSchema(AppSchema):
    order_id: int
    principal_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    commission_amount: Decimal = Field(default=Decimal("0.00"), ge=0)
    shipping_cost: Decimal = Field(default=Decimal("0.00"), ge=0)
    pay_status: int = Field(default=0, ge=0, le=1)
    remark: str = ""


class BrushCostQuerySchema(PaginationQuery):
    shop_id: int | None = None
    pay_status: int | None = None
