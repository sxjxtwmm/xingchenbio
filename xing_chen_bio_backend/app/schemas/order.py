"""Order, fulfillment, and finance schemas (create, update, query, and state transitions)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.core.constants import (
    DeliveryType,
    LogisticsCompany,
    OrderChannel,
    OrderItemType,
    OrderStatus,
    OrderType,
    QualityStatus,
    RECEIVABLE_ADJUSTMENT_KINDS,
    RefundKind,
    ReturnStatus,
    ReturnType,
    SampleStatus,
    SettlementType,
    StatementStatus,
    TaxpayerType,
)
from app.schemas.base import AppSchema, PaginationQuery


# --- Order ---


class OrderItemInput(AppSchema):
    sku_id: int
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    unit: str = Field(default="", max_length=20, description="数量单位，如 g / kg / ml / L，支持自由填写")
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=4)
    markup_amount: Decimal | None = Field(
        default=None,
        max_digits=14,
        decimal_places=4,
        description=(
            "加价金额（当未直接传 unit_price 时，系统按 成本快照+加价金额 计算单价）；"
            "允许为负表示降价，低于成本时由后端低价风控拦截或经财务/管理员放行并审计"
        ),
    )
    manual_cost_price: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=14,
        decimal_places=4,
        description="仅当系统暂无批次/报价/历史采购成本时，允许兜底录入成本快照",
    )
    line_type: OrderItemType = Field(
        default=OrderItemType.NORMAL,
        description="明细类型：NORMAL 正常销售 / GIFT 随货赠品 / SAMPLE 随单样品 / COMP 赔偿补发；非普通行按 0 元处理且必须填写原因",
    )
    line_reason: str | None = Field(
        default=None,
        max_length=255,
        description="赠品/样品/赔偿原因，非普通行必填，最长 255 字",
    )

    @model_validator(mode="after")
    def _validate_price_by_line_type(self) -> OrderItemInput:
        reason = (self.line_reason or "").strip()
        self.line_reason = reason or None

        if self.line_type != OrderItemType.NORMAL:
            if not reason:
                raise ValueError("赠品/随单样品/赔偿行必须填写原因（line_reason）")
            if self.unit_price is not None and self.unit_price != Decimal("0"):
                raise ValueError(
                    "赠品/样品/赔偿行按 0 元处理，不能填写非 0 成交单价；"
                    "如需向客户收费，请改用普通销售行（NORMAL）"
                )
            if self.markup_amount is not None and self.markup_amount != Decimal("0"):
                raise ValueError("赠品/样品/赔偿行不支持加价金额（markup_amount）")
            return self

        if self.unit_price is None and self.markup_amount is None:
            raise ValueError("unit_price（成交单价）与 markup_amount（加价金额）至少填写一项")
        return self


class OrderCreateSchema(AppSchema):
    shop_id: int
    order_channel: OrderChannel | None = Field(
        default=None,
        description="订单渠道：ONLINE 线上订单（订单号=线上订单号） / OFFLINE 线下订单（自动生成订单号）",
    )
    platform_order_no: str = Field(default="", max_length=64)
    order_type: OrderType = OrderType.NORMAL
    customer_id: int = Field(..., ge=1, description="客户ID（必填）")
    employee_id: int | None = None
    consignee: str = Field(default="", max_length=50, description="收货人姓名，最长 50 字")
    consignee_phone: str = Field(default="", max_length=20, description="收货电话，最长 20 字")
    consignee_address: str = Field(default="", max_length=255, description="收货地址，最长 255 字")
    is_exclude_stat: int = Field(default=0, ge=0, le=1)
    paid: bool = Field(
        default=True,
        description="是否下单即已收款：true 自动生成一条报单收款流水；false 记为挂账（未收款）",
    )
    settlement_type: SettlementType | None = Field(
        default=None,
        description="结算方式：PREPAID 现结 / MONTHLY 月结（留空时月结客户挂账自动识别为 MONTHLY）",
    )
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止超时重试重复建单")
    remark: str = Field(default="", max_length=500, description="订单备注，最长 500 字")
    source_order_id: int | None = Field(
        default=None, description="售后补发单关联的原销售订单ID（与 source_return_id 至少一个即视为补发单）"
    )
    source_return_id: int | None = Field(
        default=None, description="售后补发单关联的销售退货单ID"
    )
    contract_id: int | None = Field(
        default=None, ge=1, description="关联销售合同ID（可选，关联后自动推进合同至执行中）"
    )
    items: list[OrderItemInput] = Field(..., min_length=1, max_length=500, description="订单明细，单次最多 500 行")


class OrderUpdateSchema(AppSchema):
    platform_order_no: str | None = Field(default=None, max_length=64)
    consignee: str | None = Field(default=None, max_length=50)
    consignee_phone: str | None = Field(default=None, max_length=20)
    consignee_address: str | None = Field(default=None, max_length=255)
    remark: str | None = Field(default=None, max_length=500)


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
    order_channel: OrderChannel | None = None
    entity_id: int | None = None
    taxpayer_type: TaxpayerType | None = None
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

    @model_validator(mode="after")
    def _validate_date_range(self) -> OrderQuerySchema:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


# --- Delivery ---


class DeliveryItemInput(AppSchema):
    order_item_id: int
    sku_id: int | None = Field(default=None, ge=1, description="仓库实发SKU ID，留空则默认同订单行SKU")
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    unit: str = Field(default="", max_length=20, description="实发单位（如 g/kg/ml/L/袋/瓶）")
    order_fulfill_qty: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=14,
        decimal_places=4,
        description="本行折算抵扣订单行的数量（换规格/多对1发货时可选，必须大于0；发齐尾差由服务端按剩余量兜底）",
    )
    drop_ship_cost_price: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=14,
        decimal_places=4,
        description="供应商代发单位成本；留空时回退订单行成本快照，不能静默按0入账",
    )
    remark: str = ""


class DeliveryCreateSchema(AppSchema):
    order_id: int
    warehouse_id: int = Field(default=0, ge=0)
    delivery_type: DeliveryType = DeliveryType.SELF
    supplier_id: int | None = None
    logistics_company: LogisticsCompany = Field(..., description="物流公司（必填）")
    tracking_no: str = ""
    shipping_cost: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2, description="物流成本（必填）")
    remark: str = ""
    mark_completed: bool = Field(
        default=False,
        description="本批发货后是否直接标记订单已发齐（适用于仓库换规格/多对1配货）",
    )
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止重试重复发货扣库存")
    items: list[DeliveryItemInput] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_drop_ship(self) -> DeliveryCreateSchema:
        if self.delivery_type == DeliveryType.DROP_SHIP and (self.supplier_id is None or self.supplier_id <= 0):
            raise ValueError("供应商代发 (DROP_SHIP) 时必须填写有效的 supplier_id")
        if self.delivery_type == DeliveryType.SELF and self.warehouse_id <= 0:
            raise ValueError("自仓发货 (SELF) 时必须选择出库仓库")
        return self


class DeliveryPackageInput(AppSchema):
    warehouse_id: int = Field(default=0, ge=0)
    delivery_type: DeliveryType = DeliveryType.SELF
    supplier_id: int | None = None
    logistics_company: LogisticsCompany = Field(..., description="物流公司（必填）")
    tracking_no: str = ""
    shipping_cost: Decimal = Field(..., ge=0, max_digits=14, decimal_places=2, description="物流成本（必填）")
    remark: str = ""
    items: list[DeliveryItemInput] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_package(self) -> DeliveryPackageInput:
        if self.delivery_type == DeliveryType.DROP_SHIP and (self.supplier_id is None or self.supplier_id <= 0):
            raise ValueError("供应商代发 (DROP_SHIP) 时必须填写有效的 supplier_id")
        if self.delivery_type == DeliveryType.SELF and self.warehouse_id <= 0:
            raise ValueError("自仓发货 (SELF) 时必须选择出库仓库")
        return self


class DeliveryBatchCreateSchema(AppSchema):
    order_id: int
    mark_completed: bool = Field(default=False, description="本批发货后是否直接标记订单已发齐")
    idempotency_key: str = Field(default="", max_length=64, description="可选幂等键，防止重试重复发货扣库存")
    packages: list[DeliveryPackageInput] = Field(..., min_length=1)


class DeliveryQuerySchema(PaginationQuery):
    order_id: int | None = None
    shop_id: int | None = None
    warehouse_id: int | None = None
    delivery_type: str | None = None
    status: str | None = None


class DeliveryTrackingUpdateSchema(AppSchema):
    logistics_company: LogisticsCompany = Field(..., description="物流公司（必填）")
    tracking_no: str = Field(..., min_length=1, max_length=64, description="物流单号（必填）")

    @field_validator("tracking_no")
    @classmethod
    def _strip_tracking_no(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not cleaned:
            raise ValueError("物流单号不能为空")
        return cleaned


# --- Sales Return ---


class SalesReturnItemInput(AppSchema):
    order_item_id: int
    batch_id: int | None = None
    return_qty: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    # 注：return_qty 以订单单位计量，实物换算数量由服务端按换算系数计算
    return_type: ReturnType = ReturnType.RETURN_AND_REFUND
    quality_status: QualityStatus = QualityStatus.GOOD_RESTOCK

    @field_validator("quality_status")
    @classmethod
    def _reject_system_only_quality(cls, v: QualityStatus) -> QualityStatus:
        # 过期隔离(4)由库存服务按批次效期自动判定，不允许人工直接指定；
        # 与 ReturnDispositionInput 保持一致，避免传入后被误当报废导致库存蒸发。
        if v not in (
            QualityStatus.GOOD_RESTOCK,
            QualityStatus.DEFECT_QUARANTINE,
            QualityStatus.SCRAP,
        ):
            raise ValueError("退货质量结论只能是：良品回库 / 次品隔离 / 报废销毁")
        return v


class SalesReturnCreateSchema(AppSchema):
    order_id: int
    warehouse_id: int = Field(default=0, ge=0)
    logistics_company: str = ""
    tracking_no: str = ""
    return_reason: str = ""
    remark: str = ""
    auto_store: bool = Field(
        default=False,
        description="是否直接质检入库（默认 False，严格走 申请 APPLY -> 签收 RECEIVED -> 质检入库 STORED 流程）",
    )
    idempotency_key: str = Field(
        default="",
        max_length=64,
        description="可选幂等键，防止超时重试重复创建退货单或重复回库",
    )
    items: list[SalesReturnItemInput] = Field(..., min_length=1)


class ReturnDispositionInput(AppSchema):
    """收货质检时的单条处置分配；同一退货行可提交多条不同结论（按数量拆分）。"""

    return_item_id: int
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    quality_status: QualityStatus
    remark: str = Field(default="", max_length=255)

    @field_validator("quality_status")
    @classmethod
    def _reject_system_only_quality(cls, v: QualityStatus) -> QualityStatus:
        # 过期隔离(4)由库存服务按批次效期自动判定，不允许人工直接指定
        if v not in (
            QualityStatus.GOOD_RESTOCK,
            QualityStatus.DEFECT_QUARANTINE,
            QualityStatus.SCRAP,
        ):
            raise ValueError("质检结论只能是：良品回库 / 次品隔离 / 报废销毁")
        return v


class SalesReturnStatusUpdateSchema(AppSchema):
    status: ReturnStatus
    remark: str | None = None
    # 仅在 RECEIVED/APPLY -> STORED 质检入库时使用；为空则兼容旧的整行 quality_status 路径
    dispositions: list[ReturnDispositionInput] | None = None


class SalesReturnQuerySchema(PaginationQuery):
    order_id: int | None = None
    customer_id: int | None = None
    status: str | None = None


# --- Sample ---


class SampleItemInput(AppSchema):
    sku_id: int
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    unit: str = Field(default="", max_length=20, description="样品单位，如 g / ml / kg / L，支持自由填写")
    sample_fee: Decimal = Field(default=Decimal("0.00"))
    batch_id: int | None = None

    @field_validator("sample_fee")
    @classmethod
    def _validate_item_sample_fee(cls, value: Decimal) -> Decimal:
        if value < Decimal("0"):
            raise ValueError("每个 SKU 样品费最小只能为 0 元，不能为负数")
        return value.quantize(Decimal("0.01"))


class SampleOrderCreateSchema(AppSchema):
    shop_id: int
    customer_id: int
    warehouse_id: int = Field(default=0, ge=0)
    employee_id: int | None = None
    consignee: str = Field(default="", max_length=50)
    consignee_phone: str = Field(default="", max_length=32)
    consignee_address: str = Field(default="", max_length=255)
    sample_fee: Decimal | None = Field(default=None)
    shipping_fee: Decimal = Field(default=Decimal("0.00"), ge=0)
    logistics_company: str = Field(default="", max_length=50)
    tracking_no: str = Field(default="", max_length=64)
    remark: str = Field(default="", max_length=500)
    idempotency_key: str = Field(
        default="",
        max_length=64,
        description="可选幂等键，防止超时重试重复创建打样单或重复扣减库存",
    )
    items: list[SampleItemInput] = Field(..., min_length=1)

    @field_validator("sample_fee")
    @classmethod
    def _validate_order_sample_fee(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value < Decimal("0"):
            raise ValueError("样品费最小只能为 0 元，不能为负数")
        return value.quantize(Decimal("0.01")) if value is not None else None


class SampleStatusUpdateSchema(AppSchema):
    status: SampleStatus
    warehouse_id: int | None = Field(default=None, ge=1, description="寄出时补录出库仓库ID")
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
    pay_amount: Decimal = Field(..., ge=Decimal("0.01"), le=Decimal("999999999999.99"))
    pay_method: str = Field(default="bank_transfer", max_length=20)
    third_party_no: str = Field(default="", max_length=64)
    idempotency_key: str = Field(default="", max_length=64)
    remark: str = Field(default="", max_length=255)

    @field_validator("pay_amount")
    @classmethod
    def _validate_pay_amount_scale(cls, value: Decimal) -> Decimal:
        dec = Decimal(str(value))
        if dec != dec.quantize(Decimal("0.01")):
            raise ValueError("收款金额最多保留 2 位小数")
        return dec.quantize(Decimal("0.01"))


class PaymentQuerySchema(PaginationQuery):
    order_id: int | None = None
    status: int | None = None


class RefundCreateSchema(AppSchema):
    order_id: int
    return_id: int | None = None
    refund_amount: Decimal = Field(..., ge=Decimal("0.01"), le=Decimal("999999999999.99"))
    refund_method: str = Field(default="bank_transfer", max_length=20)
    refund_kind: RefundKind | None = Field(
        default=None,
        description="退款性质；不传时按关联退货单类型推断，无退货单记为 OTHER",
    )
    third_party_no: str = Field(default="", max_length=64)
    idempotency_key: str = Field(default="", max_length=64)
    remark: str = Field(default="", max_length=255)

    @field_validator("refund_kind")
    @classmethod
    def _reject_bad_debt_cash_refund(cls, value: RefundKind | None) -> RefundKind | None:
        if value == RefundKind.BAD_DEBT:
            raise ValueError("坏账核销不涉及现金退款，请使用「应收调整」功能")
        return value

    @field_validator("refund_amount")
    @classmethod
    def _validate_refund_amount_scale(cls, value: Decimal) -> Decimal:
        dec = Decimal(str(value))
        if dec != dec.quantize(Decimal("0.01")):
            raise ValueError("退款金额最多保留 2 位小数")
        return dec.quantize(Decimal("0.01"))


class RefundQuerySchema(PaginationQuery):
    order_id: int | None = None
    return_id: int | None = None
    status: str | None = None
    refund_kind: RefundKind | None = None


class RefundApproveSchema(AppSchema):
    remark: str = Field(default="", max_length=255)


class RefundRejectSchema(AppSchema):
    reason: str = Field(..., min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        text = (value or "").strip()
        if not text:
            raise ValueError("驳回原因不能为空")
        return text


class ReceivableAdjustmentSchema(AppSchema):
    """非退货类应收贷项调整（红冲/折让/赔偿/坏账），不退还现金，只冲减未收应收。"""

    order_id: int
    amount: Decimal = Field(..., ge=Decimal("0.01"), le=Decimal("999999999999.99"))
    adjust_kind: RefundKind = Field(
        ..., description="PRICE_DIFF/COMPENSATION/BAD_DEBT/OTHER，不能是退货数量类"
    )
    reason: str = Field(..., min_length=1, max_length=255)
    idempotency_key: str = Field(default="", max_length=64)

    @field_validator("amount")
    @classmethod
    def _validate_amount_scale(cls, value: Decimal) -> Decimal:
        dec = Decimal(str(value))
        if dec != dec.quantize(Decimal("0.01")):
            raise ValueError("调整金额最多保留 2 位小数")
        return dec.quantize(Decimal("0.01"))

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        text = (value or "").strip()
        if not text:
            raise ValueError("调整原因不能为空")
        return text

    @model_validator(mode="after")
    def _validate_kind(self):
        if self.adjust_kind not in RECEIVABLE_ADJUSTMENT_KINDS:
            raise ValueError("退货数量类调整必须走退货/质检流程，不能登记为应收调整")
        return self


class BrushCostCreateSchema(AppSchema):
    order_id: int
    principal_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)
    commission_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)
    shipping_cost: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)
    pay_status: int = Field(default=0, ge=0, le=1)
    remark: str = Field(default="", max_length=255)


class BrushCostQuerySchema(PaginationQuery):
    shop_id: int | None = None
    pay_status: int | None = None


# --- Monthly Statement (`monthly_statement`) ---


class MonthlyStatementGenerateSchema(AppSchema):
    period: str = Field(..., pattern=r"^\d{4}-\d{2}$", description="自然月账期，格式 YYYY-MM")
    customer_id: int | None = Field(default=None, ge=1, description="指定客户ID；留空则为所有当月有未入账单月结订单的客户批量生成")
    remark: str = Field(default="", max_length=500)


class MonthlyStatementQuerySchema(PaginationQuery):
    period: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    customer_id: int | None = None
    status: StatementStatus | None = None
    overdue_only: bool = False


class MonthlyStatementSettleSchema(AppSchema):
    pay_amount: Decimal = Field(
        ...,
        ge=Decimal("0.01"),
        le=Decimal("999999999999.99"),
        description="本次打款金额",
    )
    pay_method: str = Field(default="bank_transfer", max_length=20)
    # 核销分摊子流水号为「原号-001」，预留 4 位后缀，原号最长 60，避免超过 VARCHAR(64)。
    third_party_no: str = Field(default="", max_length=60)
    idempotency_key: str = Field(default="", max_length=64)
    remark: str = Field(default="", max_length=255)

    @field_validator("pay_amount")
    @classmethod
    def _validate_settle_amount_scale(cls, value: Decimal) -> Decimal:
        dec = Decimal(str(value))
        if dec != dec.quantize(Decimal("0.01")):
            raise ValueError("核销收款金额最多保留 2 位小数")
        return dec.quantize(Decimal("0.01"))
