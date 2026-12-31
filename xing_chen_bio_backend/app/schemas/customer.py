"""Partner schemas aligned with customer, company_contact, customer_shop_rel, supplier, supplier_quote."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.core.constants import (
    ContactRelType,
    CustomerFollowStage,
    CustomerLevel,
    CustomerType,
    FollowUpLostReason,
    FollowUpType,
    SettlementType,
    TaxpayerType,
)
from app.schemas.base import AppSchema, PaginationQuery


class CompanyContactInput(AppSchema):
    contact_name: str = Field(..., min_length=1, max_length=50)
    contact_phone: str = ""
    position: str = ""
    is_default: int = Field(default=0, ge=0, le=1)
    remark: str = ""


class CompanyContactUpdateSchema(AppSchema):
    contact_name: str | None = Field(default=None, min_length=1, max_length=50)
    contact_phone: str | None = None
    position: str | None = None
    is_default: int | None = Field(default=None, ge=0, le=1)
    remark: str | None = None


class CompanyContactCreateSchema(CompanyContactInput):
    rel_type: ContactRelType
    rel_id: int


def _normalize_interested_products(value: object) -> list[str]:
    if value is None or value == "":
        return []
    raw_items: list[str]
    if isinstance(value, str):
        raw_items = [part.strip() for part in value.replace("，", ",").split(",")]
    elif isinstance(value, list):
        raw_items = [str(item).strip() for item in value]
    else:
        raise ValueError("客户关注的商品必须为字符串列表")
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if not item:
            continue
        item = item[:80]
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
        if len(cleaned) >= 50:
            break
    return cleaned


class CustomerCreateSchema(AppSchema):
    customer_type: CustomerType = CustomerType.FACTORY
    customer_name: str = Field(..., min_length=1, max_length=255)
    license_name: str = ""
    credit_code: str = ""
    contact_person: str = ""
    phone: str = ""
    level: CustomerLevel = CustomerLevel.NORMAL
    owner_shop_id: int | None = Field(default=None, ge=1, description="归属店铺ID，留空默认当前账号所属店铺")
    is_public_pool: int | None = Field(default=None, ge=0, le=1, description="是否公海客户（0否/1是）")
    interested_products: list[str] = Field(default_factory=list, description="客户关注的商品列表")
    settlement_type: SettlementType = SettlementType.PREPAID
    monthly_due_day: int = Field(default=15, ge=1, le=31, description="月结次月结清日（1-31，31表示次月底）")
    credit_limit: Decimal = Field(default=Decimal("0.00"), ge=0, description="信用额度，0表示不限")
    contacts: list[CompanyContactInput] = Field(default_factory=list)

    @field_validator("owner_shop_id", mode="before")
    @classmethod
    def _normalize_create_owner_shop_id(cls, value):
        if value in ("", None, 0, "0"):
            return None
        return value

    @field_validator("interested_products", mode="before")
    @classmethod
    def _validate_create_interested_products(cls, value):
        return _normalize_interested_products(value)

    @model_validator(mode="after")
    def _validate_factory_required_fields(self) -> CustomerCreateSchema:
        if self.customer_type == CustomerType.FACTORY:
            missing: list[str] = []
            if not self.license_name:
                missing.append("营业执照全称")
            if not self.credit_code:
                missing.append("统一信用代码")
            if not self.contact_person:
                missing.append("主联系人")
            if not self.phone:
                missing.append("联系电话")
            if missing:
                raise ValueError(f"工厂客户必须填写：{'、'.join(missing)}")
        return self


class CustomerUpdateSchema(AppSchema):
    customer_type: CustomerType | None = None
    customer_name: str | None = Field(default=None, min_length=1, max_length=255)
    license_name: str | None = None
    credit_code: str | None = None
    contact_person: str | None = None
    phone: str | None = None
    level: CustomerLevel | None = None
    owner_shop_id: int | None = Field(default=None, ge=0)
    is_public_pool: int | None = Field(default=None, ge=0, le=1)
    interested_products: list[str] | None = None
    settlement_type: SettlementType | None = None
    monthly_due_day: int | None = Field(default=None, ge=1, le=31)
    credit_limit: Decimal | None = Field(default=None, ge=0)
    status: int | None = Field(default=None, ge=0, le=1)

    @field_validator("owner_shop_id", mode="before")
    @classmethod
    def _normalize_update_owner_shop_id(cls, value):
        if value == "":
            return 0
        return value

    @field_validator("interested_products", mode="before")
    @classmethod
    def _validate_update_interested_products(cls, value):
        if value is None:
            return None
        return _normalize_interested_products(value)


class CustomerClaimSchema(AppSchema):
    shop_id: int | None = Field(default=None, ge=1, description="认领归属店铺ID，留空默认当前账号所属店铺")
    customer_type: CustomerType | None = Field(default=None, description="认领后客户类型（默认个人客户或保留原类型）")

    @field_validator("shop_id", mode="before")
    @classmethod
    def _normalize_claim_shop_id(cls, value):
        if value in ("", None, 0, "0"):
            return None
        return value


class CustomerShopBindSchema(AppSchema):
    shop_id: int


class CustomerMergeSchema(AppSchema):
    source_customer_ids: list[int] = Field(..., min_length=1)
    target_customer_id: int


class CustomerQuerySchema(PaginationQuery):
    customer_type: int | None = None
    pool_scope: str | None = None  # ALL / PRIVATE / PUBLIC
    owner_shop_id: int | None = None
    level: str | None = None
    follow_stage: str | None = None
    follow_status: str | None = None  # DUE_TODAY / OVERDUE / STALE_7D / NO_FOLLOW
    settlement_type: str | None = None
    status: int | None = None


class CustomerFollowUpCreateSchema(AppSchema):
    follow_type: FollowUpType = FollowUpType.WECHAT
    stage: CustomerFollowStage = CustomerFollowStage.CONTACTING
    contact_id: int | None = Field(default=None, ge=1, description="本次沟通客户联系人ID（可选）")
    expected_amount: Decimal | None = Field(default=None, ge=0, description="预计/报价意向金额（元，可选）")
    lost_reason: FollowUpLostReason | None = Field(default=None, description="暂缓/流失原因（仅 stage=LOST 时有效）")
    content: str = Field(..., min_length=1, max_length=2000, description="本次沟通纪要")
    next_follow_at: datetime | None = Field(default=None, description="下次计划跟进时间")
    next_plan: str = Field(default="", max_length=500, description="下一步行动计划")
    interested_products: list[str] | None = Field(default=None, description="顺带更新客户关注商品（可选）")

    @field_validator("contact_id", mode="before")
    @classmethod
    def _normalize_contact_id(cls, value):
        if value in ("", None, 0, "0"):
            return None
        return value

    @field_validator("expected_amount", mode="before")
    @classmethod
    def _normalize_expected_amount(cls, value):
        if value in ("", None):
            return None
        return value

    @field_validator("lost_reason", mode="before")
    @classmethod
    def _normalize_lost_reason(cls, value):
        if value in ("", None):
            return None
        return value

    @field_validator("content")
    @classmethod
    def _validate_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("请填写本次跟进沟通内容")
        return cleaned

    @field_validator("next_follow_at", mode="before")
    @classmethod
    def _normalize_next_follow_at(cls, value):
        if value in ("", None):
            return None
        return value

    @field_validator("interested_products", mode="before")
    @classmethod
    def _validate_followup_products(cls, value):
        if value is None:
            return None
        return _normalize_interested_products(value)


class CustomerFollowUpUpdateSchema(AppSchema):
    follow_type: FollowUpType | None = None
    stage: CustomerFollowStage | None = None
    contact_id: int | None = Field(default=None, ge=0)
    expected_amount: Decimal | None = Field(default=None, ge=0)
    lost_reason: FollowUpLostReason | None = None
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    next_follow_at: datetime | None = None
    next_plan: str | None = Field(default=None, max_length=500)

    @field_validator("contact_id", mode="before")
    @classmethod
    def _normalize_upd_contact_id(cls, value):
        if value == "":
            return 0
        return value

    @field_validator("expected_amount", mode="before")
    @classmethod
    def _normalize_upd_expected_amount(cls, value):
        if value == "":
            return None
        return value

    @field_validator("lost_reason", mode="before")
    @classmethod
    def _normalize_upd_lost_reason(cls, value):
        if value in ("", None):
            return None
        return value

    @field_validator("content")
    @classmethod
    def _validate_upd_content(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("跟进沟通内容不能为空")
        return cleaned

    @field_validator("next_follow_at", mode="before")
    @classmethod
    def _normalize_upd_next_follow_at(cls, value):
        if value in ("", None):
            return None
        return value


class CustomerFollowUpCommentSchema(AppSchema):
    comment: str = Field(..., min_length=1, max_length=500, description="主管点评内容")

    @field_validator("comment")
    @classmethod
    def _validate_comment(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("请输入主管点评内容")
        return cleaned


class CustomerBatchReleaseSchema(AppSchema):
    customer_ids: list[int] = Field(..., min_length=1, max_length=200, description="要释放至公海的客户ID列表")
    reason: str = Field(default="", max_length=200, description="释放原因（可选）")


class FollowUpTaskQuerySchema(PaginationQuery):
    bucket: str = Field(default="ALL", description="ALL / OVERDUE / DUE_TODAY / STALE / POOL_RISK / NO_FOLLOW")
    shop_id: int | None = None
    employee_id: int | None = None
    stage: str | None = None


class FollowUpQuerySchema(PaginationQuery):
    customer_id: int | None = None
    employee_id: int | None = None
    shop_id: int | None = None
    follow_type: str | None = None
    stage: str | None = None
    start_date: date | None = None
    end_date: date | None = None


class SupplierCreateSchema(AppSchema):
    supplier_code: str = Field(..., min_length=1, max_length=64, description="供应商编码（必填）")
    supplier_name: str = Field(..., min_length=1, max_length=255)
    contact_person: str = ""
    contact_phone: str = ""
    address: str = ""
    bank_name: str = ""
    bank_account: str = ""
    bank_cnaps: str = ""
    credit_code: str = ""
    taxpayer_type: TaxpayerType = TaxpayerType.GENERAL
    registered_capital: str = ""

    @field_validator("supplier_code")
    @classmethod
    def _validate_supplier_code(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("供应商编码不能为空")
        return cleaned


class SupplierUpdateSchema(AppSchema):
    supplier_code: str | None = Field(default=None, min_length=1, max_length=64)
    supplier_name: str | None = Field(default=None, min_length=1, max_length=255)
    contact_person: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    bank_name: str | None = None
    bank_account: str | None = None
    bank_cnaps: str | None = None
    credit_code: str | None = None
    taxpayer_type: TaxpayerType | None = None
    registered_capital: str | None = None
    status: int | None = Field(default=None, ge=0, le=1)

    @field_validator("supplier_code")
    @classmethod
    def _validate_supplier_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("供应商编码不能为空")
        return cleaned


class SupplierQuerySchema(PaginationQuery):
    taxpayer_type: TaxpayerType | None = None
    status: int | None = None


class SupplierQuoteCreateSchema(AppSchema):
    supplier_id: int
    sku_id: int
    quote_price: Decimal = Field(..., gt=0)
    is_tax_included: int = Field(default=1, ge=0, le=1)
    min_order_qty: Decimal = Field(default=Decimal("1.0000"), gt=0)
    quote_date: date | None = None
    valid_start_date: date | None = None
    valid_end_date: date | None = None
    remark: str = ""

    @model_validator(mode="after")
    def _validate_dates(self) -> SupplierQuoteCreateSchema:
        if (
            self.valid_start_date is not None
            and self.valid_end_date is not None
            and self.valid_end_date < self.valid_start_date
        ):
            raise ValueError("报价截止日期不能早于生效日期")
        return self


class SupplierQuoteItemInput(AppSchema):
    sku_id: int
    quote_price: Decimal = Field(..., gt=0)
    min_order_qty: Decimal = Field(default=Decimal("1.0000"), gt=0)
    is_tax_included: int | None = Field(default=None, ge=0, le=1)
    remark: str = ""


class SupplierQuoteBatchCreateSchema(AppSchema):
    supplier_id: int
    is_tax_included: int = Field(default=1, ge=0, le=1)
    quote_date: date | None = None
    valid_start_date: date | None = None
    valid_end_date: date | None = None
    remark: str = ""
    items: list[SupplierQuoteItemInput] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_items_and_dates(self) -> SupplierQuoteBatchCreateSchema:
        seen: set[int] = set()
        for it in self.items:
            if it.sku_id in seen:
                raise ValueError(f"同一张报价单中存在重复的 SKU ({it.sku_id})，请合并或移除重复行")
            seen.add(it.sku_id)
        if (
            self.valid_start_date is not None
            and self.valid_end_date is not None
            and self.valid_end_date < self.valid_start_date
        ):
            raise ValueError("报价截止日期不能早于生效日期")
        return self


class SupplierQuoteUpdateSchema(AppSchema):
    quote_price: Decimal | None = Field(default=None, gt=0)
    is_tax_included: int | None = Field(default=None, ge=0, le=1)
    min_order_qty: Decimal | None = Field(default=None, gt=0)
    valid_start_date: date | None = None
    valid_end_date: date | None = None
    status: int | None = Field(default=None, ge=0, le=1)
    remark: str | None = None

    @model_validator(mode="after")
    def _validate_dates(self) -> SupplierQuoteUpdateSchema:
        if (
            self.valid_start_date is not None
            and self.valid_end_date is not None
            and self.valid_end_date < self.valid_start_date
        ):
            raise ValueError("报价截止日期不能早于生效日期")
        return self


class SupplierQuoteQuerySchema(PaginationQuery):
    supplier_id: int | None = None
    sku_id: int | None = None
    active_only: bool = False
