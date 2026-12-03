"""Org models strictly mapped 1:1 to company, shop, warehouse, employee, employee_shop_charge, sys_dict."""

from __future__ import annotations

from datetime import date

from sqlalchemy import Date, Index, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import TaxpayerType
from app.models.base import (
    BaseModel,
    SharedTenantMixin,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class Company(BaseModel, TimestampMixin, SoftDeleteMixin):
    """租户总公司表 (`company`)."""

    __tablename__ = "company"
    __table_args__ = (
        UniqueConstraint("company_code", "deleted_at", name="uk_company_code"),
        Index("idx_company_taxno", "tax_no"),
    )

    company_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_person: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    legal_person: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    tax_no: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class LegalEntity(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """集团下属经营主体 / 法人公司档案表 (`legal_entity`).

    用于同一集团租户内管理多个营业执照主体（如 1 家一般纳税人 + 多家小规模公司），
    各店铺绑定所属主体，实现共享库存与跨主体/跨资质筛选统计。
    """

    __tablename__ = "legal_entity"
    __table_args__ = (
        Index("idx_entity_company_taxpayer", "company_id", "taxpayer_type"),
        Index("idx_entity_company_taxno", "company_id", "tax_no"),
        Index("idx_entity_company_status", "company_id", "status"),
    )

    entity_code: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    entity_name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    taxpayer_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=TaxpayerType.SMALL_SCALE.value
    )
    tax_no: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    legal_person: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    bank_name: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    bank_account: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    bank_cnaps: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    contact_person: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    contact_phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class Shop(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """销售店铺渠道表 (`shop`)."""

    __tablename__ = "shop"
    __table_args__ = (
        Index("idx_shop_company", "company_id"),
        Index("idx_shop_company_entity", "company_id", "entity_id"),
    )

    entity_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    shop_name: Mapped[str] = mapped_column(String(100), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), nullable=False)  # 1688/TMALL/DOUYIN/OFFLINE
    shop_url: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class Warehouse(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """仓库表 (`warehouse`)."""

    __tablename__ = "warehouse"
    __table_args__ = (
        UniqueConstraint("company_id", "warehouse_code", "deleted_at", name="uk_company_code"),
        Index("idx_company", "company_id", "deleted_at"),
    )

    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    warehouse_name: Mapped[str] = mapped_column(String(128), nullable=False)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    contact: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    is_enable: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")


class Employee(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """员工信息表 (`employee`)."""

    __tablename__ = "employee"
    __table_args__ = (
        Index("idx_emp_company_status", "company_id", "status"),
        Index("idx_emp_company_phone", "company_id", "phone"),
    )

    name: Mapped[str] = mapped_column(String(50), nullable=False)
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True, default="")
    id_card: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class EmployeeShopCharge(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """员工店铺负责关联表 (`employee_shop_charge`).

    Note: `active_uk` is a MySQL VIRTUAL generated column managed at the DDL layer.
    """

    __tablename__ = "employee_shop_charge"
    __table_args__ = (
        Index("idx_company_emp", "company_id", "employee_id", "is_valid"),
        Index("idx_company_shop", "company_id", "shop_id", "is_valid"),
    )

    employee_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_valid: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class SysDict(BaseModel, SharedTenantMixin, TimestampMixin, SoftDeleteMixin):
    """系统字典表 (`sys_dict`, company_id=0 为全局通用字典)."""

    __tablename__ = "sys_dict"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "dict_type",
            "dict_code",
            "deleted_at",
            name="uk_dict_company_type_code",
        ),
        Index("idx_dict_company_type_sort", "company_id", "dict_type", "status", "sort"),
    )

    dict_type: Mapped[str] = mapped_column(String(50), nullable=False)
    dict_code: Mapped[str] = mapped_column(String(50), nullable=False)
    dict_label: Mapped[str] = mapped_column(String(100), nullable=False)
    dict_value: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    sort: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
