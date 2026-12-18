"""Product models strictly mapped 1:1 to `product` and `product_sku`."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import CheckConstraint, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    BaseModel,
    SharedTenantMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class Product(BaseModel, SharedTenantMixin, TimestampMixin, SoftDeleteMixin):
    """商品SPU主表 (`product`, company_id=0 为全局共享商品)."""

    __tablename__ = "product"
    __table_args__ = (
        Index("idx_product_company_status", "company_id", "status"),
        Index("idx_product_company_cas", "company_id", "cas_no"),
        Index("idx_product_company_cat", "company_id", "category", "subcategory"),
    )

    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    product_alias: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    source: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    mesh_size: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    cas_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    category: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    subcategory: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    grade: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    test_method: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class ProductSku(BaseModel, SharedTenantMixin, TimestampMixin, SoftDeleteMixin):
    """商品SKU规格表 (`product_sku`, company_id=0 为全局共享SKU)."""

    __tablename__ = "product_sku"
    __table_args__ = (
        UniqueConstraint("company_id", "sku_code", "deleted_at", name="uk_sku_company_code"),
        Index("idx_sku_company_product", "company_id", "product_id"),
        Index("idx_sku_company_cas", "company_id", "cas_no"),
        CheckConstraint(
            "purity IS NULL OR (purity >= 0 AND purity <= 100)",
            name="chk_sku_purity",
        ),
    )

    product_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    package_size: Mapped[str] = mapped_column(String(50), nullable=False)
    sku_code: Mapped[str] = mapped_column(String(100), nullable=False)
    cas_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    mesh_size: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    base_unit: Mapped[str] = mapped_column(String(20), nullable=False, default="kg")
    aux_unit: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    unit_conversion: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("1.0000")
    )
    product_color: Mapped[str | None] = mapped_column(String(60), nullable=True, default="")
    extraction_method: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    grade: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    test_method: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    purity: Mapped[Decimal | None] = mapped_column(
        Numeric(5, 2), nullable=True, default=Decimal("0.00")
    )
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
