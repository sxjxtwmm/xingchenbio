"""Product SPU / SKU schemas aligned with `product` and `product_sku`."""

from __future__ import annotations

from decimal import Decimal

from pydantic import Field

from app.schemas.base import AppSchema, PaginationQuery


class ProductCreateSchema(AppSchema):
    product_name: str = Field(..., min_length=1, max_length=255)
    product_alias: str = ""
    source: str = ""
    mesh_size: str = ""
    cas_no: str = ""
    category: str = ""
    subcategory: str = ""
    grade: str = Field(default="", max_length=32)
    test_method: str = Field(default="", max_length=32)


class ProductUpdateSchema(AppSchema):
    product_name: str | None = Field(default=None, min_length=1, max_length=255)
    product_alias: str | None = None
    source: str | None = None
    mesh_size: str | None = None
    cas_no: str | None = None
    category: str | None = None
    subcategory: str | None = None
    grade: str | None = Field(default=None, max_length=32)
    test_method: str | None = Field(default=None, max_length=32)
    status: int | None = Field(default=None, ge=0, le=1)


class ProductQuerySchema(PaginationQuery):
    category: str | None = None
    cas_no: str | None = None
    scope: str | None = None  # 已废弃：单租户下忽略，仅为旧前端兼容保留
    grade: str | None = None
    extraction_method: str | None = None
    test_method: str | None = None
    status: int | None = None


class ProductSkuCreateSchema(AppSchema):
    product_id: int
    package_size: str = Field(..., min_length=1, max_length=50)
    sku_code: str = Field(..., min_length=1, max_length=100)
    cas_no: str = Field(default="", max_length=64)
    mesh_size: str = Field(default="", max_length=32)
    base_unit: str = Field(default="kg", max_length=20)
    aux_unit: str = ""
    unit_conversion: Decimal = Field(default=Decimal("1.0000"), gt=0)
    product_color: str = ""
    extraction_method: str = Field(default="", max_length=64)
    grade: str = Field(default="", max_length=32)
    test_method: str = Field(default="", max_length=32)
    purity: Decimal = Field(default=Decimal("0.00"), ge=0, le=100)


class ProductSkuUpdateSchema(AppSchema):
    package_size: str | None = Field(default=None, min_length=1, max_length=50)
    cas_no: str | None = Field(default=None, max_length=64)
    mesh_size: str | None = Field(default=None, max_length=32)
    base_unit: str | None = Field(default=None, max_length=20)
    aux_unit: str | None = None
    unit_conversion: Decimal | None = Field(default=None, gt=0)
    product_color: str | None = None
    extraction_method: str | None = Field(default=None, max_length=64)
    grade: str | None = Field(default=None, max_length=32)
    test_method: str | None = Field(default=None, max_length=32)
    purity: Decimal | None = Field(default=None, ge=0, le=100)
    status: int | None = Field(default=None, ge=0, le=1)


class ProductSkuQuerySchema(PaginationQuery):
    product_id: int | None = None
    cas_no: str | None = None
    status: int | None = None


class ProductSkuCatalogQuerySchema(ProductSkuQuerySchema):
    category: str | None = None
    grade: str | None = None
    extraction_method: str | None = None
    test_method: str | None = None
    product_status: int | None = None
