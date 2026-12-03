"""Partner schemas aligned with customer, company_contact, customer_shop_rel, supplier, supplier_quote."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.core.constants import ContactRelType, CustomerLevel, CustomerType, TaxpayerType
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


class CustomerCreateSchema(AppSchema):
    customer_type: CustomerType = CustomerType.FACTORY
    customer_name: str = Field(..., min_length=1, max_length=255)
    license_name: str = ""
    credit_code: str = ""
    contact_person: str = ""
    phone: str = ""
    level: CustomerLevel = CustomerLevel.NORMAL
    contacts: list[CompanyContactInput] = Field(default_factory=list)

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
    status: int | None = Field(default=None, ge=0, le=1)


class CustomerShopBindSchema(AppSchema):
    shop_id: int


class CustomerMergeSchema(AppSchema):
    source_customer_ids: list[int] = Field(..., min_length=1)
    target_customer_id: int


class CustomerQuerySchema(PaginationQuery):
    customer_type: int | None = None
    level: str | None = None
    status: int | None = None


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
    is_global: bool = False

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
    is_global: bool = False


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
    is_global: bool = False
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


class SupplierQuoteQuerySchema(PaginationQuery):
    supplier_id: int | None = None
    sku_id: int | None = None
    active_only: bool = False
