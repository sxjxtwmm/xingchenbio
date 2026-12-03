"""Inventory models strictly mapped 1:1 to `inventory_batch` and `inventory_log`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import InboundType
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    UBigInt,
)


class InventoryBatch(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """库存批次明细表 (`inventory_batch`).

    Enforces invariant: stock_qty == available_qty + locked_qty.
    """

    __tablename__ = "inventory_batch"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "warehouse_id",
            "sku_id",
            "batch_no",
            "deleted_at",
            name="uk_batch_unique",
        ),
        Index("idx_batch_company_sku", "company_id", "sku_id"),
        Index("idx_batch_company_expire", "company_id", "expire_date"),
        Index("idx_batch_fefo", "company_id", "warehouse_id", "sku_id", "expire_date"),
        Index("idx_batch_company_supplier", "company_id", "supplier_id"),
        Index("idx_batch_company_po", "company_id", "purchase_order_id"),
        CheckConstraint(
            "stock_qty >= 0 AND available_qty >= 0 AND locked_qty >= 0 "
            "AND stock_qty = available_qty + locked_qty",
            name="chk_batch_qty",
        ),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    inbound_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    inbound_type: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=InboundType.CG.value
    )
    batch_no: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    purchase_order_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    purchase_item_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    tracking_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    goods_name: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    spec: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    weight: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    production_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    purchase_price: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True, default=Decimal("0.0000")
    )
    stock_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    available_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    locked_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )


class InventoryLog(BaseModel, TenantMixin, CreatedOnlyMixin):
    """库存变动流水表 (`inventory_log`, 永久留存无 deleted_at)."""

    __tablename__ = "inventory_log"
    __table_args__ = (
        Index("idx_log_company_sku", "company_id", "sku_id"),
        Index("idx_log_company_ref", "company_id", "ref_type", "ref_id"),
        Index("idx_log_company_batch", "company_id", "batch_id"),
        Index(
            "idx_log_company_wh_sku_time",
            "company_id",
            "warehouse_id",
            "sku_id",
            "created_at",
        ),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    batch_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    before_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    change_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    after_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # IN/OUT/LOCK/UNLOCK/RETURN
    inbound_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    ref_type: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    ref_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    operator_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")


class InboundNoSeq(BaseModel, TenantMixin, TimestampMixin):
    """入库单号每日分仓分类型流水号计数器 (`inbound_no_seq`)."""

    __tablename__ = "inbound_no_seq"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "inbound_type",
            "biz_date",
            "warehouse_code",
            name="uk_inbound_no_seq",
        ),
    )

    inbound_type: Mapped[str] = mapped_column(String(16), nullable=False)
    biz_date: Mapped[str] = mapped_column(String(8), nullable=False)
    warehouse_code: Mapped[str] = mapped_column(String(32), nullable=False)
    current_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
