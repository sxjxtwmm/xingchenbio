"""Partner models strictly mapped 1:1 to customer, company_contact, customer_shop_rel, supplier, supplier_quote."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import Date, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import CustomerLevel, TaxpayerType
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SharedTenantMixin,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class Customer(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """客户信息表 (`customer`)."""

    __tablename__ = "customer"
    __table_args__ = (
        Index("idx_customer_company_phone", "company_id", "phone"),
        Index("idx_customer_company_taxno", "company_id", "credit_code"),
    )

    customer_type: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    customer_name: Mapped[str] = mapped_column(String(255), nullable=False)
    license_name: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    credit_code: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    contact_person: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    level: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=CustomerLevel.NORMAL.value
    )
    order_count: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class CompanyContact(BaseModel, TenantMixin, TimestampMixin):
    """客户/供应商联系人表 (`company_contact`, 无 deleted_at)."""

    __tablename__ = "company_contact"
    __table_args__ = (Index("idx_cc_company_rel", "company_id", "rel_type", "rel_id"),)

    rel_type: Mapped[str] = mapped_column(String(20), nullable=False)  # CUSTOMER / SUPPLIER
    rel_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    contact_name: Mapped[str] = mapped_column(String(50), nullable=False)
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    position: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    is_default: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=0)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")


class CustomerShopRel(BaseModel, TenantMixin, CreatedOnlyMixin):
    """客户店铺关联表 (`customer_shop_rel`, 无 deleted_at / updated_at)."""

    __tablename__ = "customer_shop_rel"
    __table_args__ = (
        UniqueConstraint("company_id", "customer_id", "shop_id", name="uk_customer_shop"),
        Index("idx_csr_company_shop", "company_id", "shop_id"),
    )

    customer_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)


class Supplier(BaseModel, SharedTenantMixin, TimestampMixin, SoftDeleteMixin):
    """供应商信息表 (`supplier`, company_id=0 为全局共享供应商)."""

    __tablename__ = "supplier"
    __table_args__ = (
        Index("idx_supplier_company_code", "company_id", "supplier_code"),
        Index("idx_supplier_company_taxno", "company_id", "credit_code"),
        Index("idx_supplier_company_status", "company_id", "status"),
    )

    supplier_code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    supplier_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_person: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    bank_name: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    bank_account: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    bank_cnaps: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    credit_code: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    taxpayer_type: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=TaxpayerType.GENERAL.value
    )
    registered_capital: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class SupplierQuote(BaseModel, SharedTenantMixin, TimestampMixin, SoftDeleteMixin):
    """供应商SKU报价台账 (`supplier_quote`, company_id=0 为全局通用报价)."""

    __tablename__ = "supplier_quote"
    __table_args__ = (
        UniqueConstraint("company_id", "quote_no", "deleted_at", name="uk_quote_company_no"),
        Index("idx_quote_company_supplier_sku", "company_id", "supplier_id", "sku_id"),
        Index(
            "idx_quote_company_sku_valid",
            "company_id",
            "sku_id",
            "status",
            "valid_start_date",
            "valid_end_date",
        ),
    )

    quote_no: Mapped[str] = mapped_column(String(32), nullable=False)
    supplier_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    quote_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    is_tax_included: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    min_order_qty: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True, default=Decimal("1.0000")
    )
    quote_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    valid_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
