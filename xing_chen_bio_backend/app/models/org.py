"""Organization models: legal entities, shops, warehouses, employees, assignments and dictionaries."""

from __future__ import annotations

from datetime import date

from sqlalchemy import Computed, Date, Index, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import TaxpayerType
from app.models.base import (
    BaseModel,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class LegalEntity(BaseModel, TimestampMixin, SoftDeleteMixin):
    """集团下属经营主体 / 法人公司档案表 (`legal_entity`).

    用于同一集团租户内管理多个营业执照主体（如 1 家一般纳税人 + 多家小规模公司），
    各店铺绑定所属主体，实现共享库存与跨主体/跨资质筛选统计。
    """

    __tablename__ = "legal_entity"
    __table_args__ = (
        Index("idx_entity_company_taxpayer", "taxpayer_type"),
        Index("idx_entity_company_taxno", "tax_no"),
        Index("idx_entity_company_status", "status"),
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


class Shop(BaseModel, TimestampMixin, SoftDeleteMixin):
    """销售店铺渠道表 (`shop`)."""

    __tablename__ = "shop"
    __table_args__ = (
        Index("idx_shop_company_entity", "entity_id"),
    )

    entity_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    shop_name: Mapped[str] = mapped_column(String(100), nullable=False)
    platform: Mapped[str] = mapped_column(String(50), nullable=False)  # 1688/TMALL/DOUYIN/OFFLINE
    shop_url: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class Warehouse(BaseModel, TimestampMixin, SoftDeleteMixin):
    """仓库表 (`warehouse`)."""

    __tablename__ = "warehouse"
    __table_args__ = (
        UniqueConstraint("warehouse_code", "deleted_at", name="uk_company_code"),
        Index("idx_company", "deleted_at"),
    )

    warehouse_code: Mapped[str] = mapped_column(String(64), nullable=False)
    warehouse_name: Mapped[str] = mapped_column(String(128), nullable=False)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    contact: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    is_enable: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")


class Employee(BaseModel, TimestampMixin, SoftDeleteMixin):
    """员工信息表 (`employee`)."""

    __tablename__ = "employee"
    __table_args__ = (
        Index("idx_emp_company_status", "status"),
        Index("idx_emp_company_phone", "phone"),
    )

    name: Mapped[str] = mapped_column(String(50), nullable=False)
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True, default="")
    id_card: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)


class EmployeeShopCharge(BaseModel, TimestampMixin, SoftDeleteMixin):
    """员工店铺负责关联表 (`employee_shop_charge`).

    `active_uk` 为数据库虚拟生成列：仅“有效且未删除”的记录为 1，其余为 NULL；
    配合唯一索引 `uk_esc_..._active` 实现同一员工+店铺至多一条生效配置
    （MySQL 唯一索引允许多个 NULL，因此失效/删除历史可保留多行）。
    使用标准 CASE 表达式以同时兼容 MySQL 与 SQLite(测试)。
    """

    __tablename__ = "employee_shop_charge"
    __table_args__ = (
        UniqueConstraint(
            "employee_id",
            "shop_id",
            "active_uk",
            name="uk_esc_company_emp_shop_active",
        ),
        Index("idx_company_emp", "employee_id", "is_valid"),
        Index("idx_company_shop", "shop_id", "is_valid"),
    )

    employee_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_valid: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    active_uk: Mapped[int | None] = mapped_column(
        UTinyInt,
        Computed(
            "CASE WHEN is_valid = 1 AND deleted_at = '1970-01-01 00:00:00' "
            "THEN 1 ELSE NULL END",
            persisted=False,
        ),
        nullable=True,
    )


class SysDict(BaseModel, TimestampMixin, SoftDeleteMixin):
    """系统字典表 (`sys_dict`, company_id=0 为全局通用字典)."""

    __tablename__ = "sys_dict"
    __table_args__ = (
        UniqueConstraint(
            "dict_type",
            "dict_code",
            "deleted_at",
            name="uk_dict_company_type_code",
        ),
        Index("idx_dict_company_type_sort", "dict_type", "status", "sort"),
    )

    dict_type: Mapped[str] = mapped_column(String(50), nullable=False)
    dict_code: Mapped[str] = mapped_column(String(50), nullable=False)
    dict_label: Mapped[str] = mapped_column(String(100), nullable=False)
    dict_value: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    sort: Mapped[int | None] = mapped_column(Integer, nullable=True, default=0)
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
