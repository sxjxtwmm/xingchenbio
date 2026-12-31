from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.core.constants import (
    ContractDirection,
    ContractFreightPayer,
    ContractSettlementType,
    ContractStatus,
    ContractTaxMode,
    ContractType,
)
from app.schemas.base import AppSchema, PaginationQuery


class ContractClauseInput(AppSchema):
    title: str = Field(..., min_length=1, max_length=128)
    body: str = Field(..., min_length=1, max_length=4000)


class PartySnapshotOverrideInput(AppSchema):
    name: str | None = Field(default=None, max_length=255)
    credit_code: str | None = Field(default=None, max_length=64)
    legal_person: str | None = Field(default=None, max_length=64)
    contact_person: str | None = Field(default=None, max_length=64)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)
    bank_name: str | None = Field(default=None, max_length=128)
    bank_account: str | None = Field(default=None, max_length=64)
    bank_cnaps: str | None = Field(default=None, max_length=32)
    taxpayer_type: str | None = Field(default=None, max_length=20)


class ContractItemInput(AppSchema):
    sku_id: int | None = Field(default=None, ge=1)
    product_name: str = Field(default="", max_length=255)
    spec_text: str = Field(default="", max_length=255)
    package_size: str = Field(default="", max_length=100)
    unit: str = Field(default="kg", max_length=20)
    quantity: Decimal = Field(..., gt=0, max_digits=14, decimal_places=4)
    unit_price: Decimal = Field(..., ge=0, max_digits=14, decimal_places=4)
    quality_standard: str = Field(default="", max_length=255)
    item_remark: str = Field(default="", max_length=255)

    @model_validator(mode="after")
    def _require_sku_or_name(self) -> ContractItemInput:
        if self.sku_id is None and not (self.product_name or "").strip():
            raise ValueError("合同明细行必须填写 product_name 或选择有效 sku_id")
        if not (self.unit or "").strip():
            self.unit = "kg"
        return self


class ContractTemplateQuerySchema(AppSchema):
    direction: ContractDirection | None = None
    contract_type: ContractType | None = None
    status: int | None = Field(default=None, ge=0, le=1)


class ContractTemplateCreateSchema(AppSchema):
    template_code: str = Field(..., min_length=2, max_length=64)
    template_name: str = Field(..., min_length=1, max_length=128)
    direction: ContractDirection
    contract_type: ContractType
    title_text: str = Field(..., min_length=1, max_length=255)
    default_tax_mode: ContractTaxMode = ContractTaxMode.TAX_INCLUDED_13
    clauses: list[ContractClauseInput] = Field(..., min_length=1, max_length=50)
    is_default: int = Field(default=0, ge=0, le=1)
    status: int = Field(default=1, ge=0, le=1)


class ContractTemplateUpdateSchema(AppSchema):
    template_name: str | None = Field(default=None, min_length=1, max_length=128)
    title_text: str | None = Field(default=None, min_length=1, max_length=255)
    default_tax_mode: ContractTaxMode | None = None
    clauses: list[ContractClauseInput] | None = Field(default=None, min_length=1, max_length=50)
    is_default: int | None = Field(default=None, ge=0, le=1)
    status: int | None = Field(default=None, ge=0, le=1)


class ContractCreateSchema(AppSchema):
    direction: ContractDirection
    contract_type: ContractType = ContractType.SPOT
    title: str = Field(default="", max_length=255)
    template_id: int | None = Field(default=None, ge=1)

    customer_id: int | None = Field(default=None, ge=1)
    supplier_id: int | None = Field(default=None, ge=1)
    contact_id: int | None = Field(default=None, ge=1)
    shop_id: int | None = Field(default=None, ge=1)
    entity_id: int | None = Field(default=None, ge=1)
    employee_id: int | None = Field(default=None, ge=1)
    source_order_id: int | None = Field(default=None, ge=1)
    source_purchase_id: int | None = Field(default=None, ge=1)

    sign_date: date | None = None
    valid_until: date | None = None
    sign_place: str = Field(default="", max_length=128)
    tax_mode: ContractTaxMode | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    settlement_type: ContractSettlementType | None = None
    deposit_ratio: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    monthly_due_day: int | None = Field(default=None, ge=1, le=31)
    freight_payer: ContractFreightPayer = ContractFreightPayer.SELLER
    delivery_days: int | None = Field(default=3, ge=0, le=3650)
    delivery_address: str = Field(default="", max_length=255)
    delivery_contact: str = Field(default="", max_length=50)
    delivery_phone: str = Field(default="", max_length=32)

    party_a_override: PartySnapshotOverrideInput | None = None
    party_b_override: PartySnapshotOverrideInput | None = None
    clauses: list[ContractClauseInput] | None = Field(default=None, max_length=50)
    items: list[ContractItemInput] = Field(default_factory=list, max_length=500)
    remark: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _validate_direction_and_dates(self) -> ContractCreateSchema:
        if self.direction == ContractDirection.SALES:
            if self.supplier_id is not None:
                raise ValueError("销售合同不允许传入 supplier_id")
            if self.source_purchase_id is not None:
                raise ValueError("销售合同不允许关联 source_purchase_id")
            if self.customer_id is None and self.source_order_id is None:
                raise ValueError("销售合同必须指定 customer_id 或 source_order_id")
        elif self.direction == ContractDirection.PURCHASE:
            if self.customer_id is not None:
                raise ValueError("采购合同不允许传入 customer_id")
            if self.source_order_id is not None:
                raise ValueError("采购合同不允许关联 source_order_id")
            if self.supplier_id is None and self.source_purchase_id is None:
                raise ValueError("采购合同必须指定 supplier_id 或 source_purchase_id")

        if self.sign_date and self.valid_until and self.valid_until < self.sign_date:
            raise ValueError("合同有效期截止日不能早于签约日期")
        return self


class ContractUpdateSchema(AppSchema):
    contract_type: ContractType | None = None
    title: str | None = Field(default=None, min_length=1, max_length=255)
    template_id: int | None = Field(default=None, ge=1)
    contact_id: int | None = Field(default=None, ge=1)
    shop_id: int | None = Field(default=None, ge=1)
    entity_id: int | None = Field(default=None, ge=1)
    employee_id: int | None = Field(default=None, ge=1)

    sign_date: date | None = None
    valid_until: date | None = None
    sign_place: str | None = Field(default=None, max_length=128)
    tax_mode: ContractTaxMode | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    settlement_type: ContractSettlementType | None = None
    deposit_ratio: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    monthly_due_day: int | None = Field(default=None, ge=1, le=31)
    freight_payer: ContractFreightPayer | None = None
    delivery_days: int | None = Field(default=None, ge=0, le=3650)
    delivery_address: str | None = Field(default=None, max_length=255)
    delivery_contact: str | None = Field(default=None, max_length=50)
    delivery_phone: str | None = Field(default=None, max_length=32)

    party_a_override: PartySnapshotOverrideInput | None = None
    party_b_override: PartySnapshotOverrideInput | None = None
    clauses: list[ContractClauseInput] | None = Field(default=None, max_length=50)
    items: list[ContractItemInput] | None = Field(default=None, max_length=500)
    remark: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _validate_dates(self) -> ContractUpdateSchema:
        if self.sign_date and self.valid_until and self.valid_until < self.sign_date:
            raise ValueError("合同有效期截止日不能早于签约日期")
        return self


class ContractQuerySchema(PaginationQuery):
    direction: ContractDirection | None = None
    contract_type: ContractType | None = None
    status: ContractStatus | None = None
    customer_id: int | None = Field(default=None, ge=1)
    supplier_id: int | None = Field(default=None, ge=1)
    shop_id: int | None = Field(default=None, ge=1)
    employee_id: int | None = Field(default=None, ge=1)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def _validate_date_range(self) -> ContractQuerySchema:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("开始日期不能晚于结束日期")
        return self


class ContractSubmitSchema(AppSchema):
    remark: str = Field(default="", max_length=500)


class ContractApproveSchema(AppSchema):
    remark: str = Field(default="", max_length=500)


class ContractRejectSchema(AppSchema):
    remark: str = Field(..., min_length=1, max_length=500)

    @field_validator("remark")
    @classmethod
    def _require_non_empty(cls, value: str) -> str:
        text = (value or "").strip()
        if not text:
            raise ValueError("驳回原因不能为空")
        return text


class ContractMarkSentSchema(AppSchema):
    remark: str = Field(default="", max_length=500)


class ContractMarkSignedSchema(AppSchema):
    sign_date: date | None = None
    remark: str = Field(default="", max_length=500)


class ContractCompleteSchema(AppSchema):
    remark: str = Field(default="", max_length=500)


class ContractVoidSchema(AppSchema):
    reason: str = Field(..., min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _require_reason(cls, value: str) -> str:
        text = (value or "").strip()
        if not text:
            raise ValueError("作废原因不能为空")
        return text
