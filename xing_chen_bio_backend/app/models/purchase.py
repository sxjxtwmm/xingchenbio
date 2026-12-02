"""Purchase models strictly mapped 1:1 to `purchase_order` and `purchase_order_item`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import Date, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import PurchaseStatus
from app.models.base import (
    BaseModel,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class PurchaseOrder(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """采购订单主表 (`purchase_order`)."""

    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("company_id", "purchase_no", "deleted_at", name="uk_po_company_purchaseno"),
        Index("idx_po_company_supplier", "company_id", "supplier_id"),
        Index("idx_po_company_employee", "company_id", "employee_id"),
        Index("idx_po_company_status_ctime", "company_id", "status", "created_at"),
    )

    purchase_no: Mapped[str] = mapped_column(String(32), nullable=False)
    supplier_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    employee_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    purchaser_name: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    shipping_fee: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    status: Mapped[int | None] = mapped_column(
        UTinyInt, nullable=True, default=PurchaseStatus.PENDING_INBOUND.value
    )
    expect_arrive_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")


class PurchaseOrderItem(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """采购订单明细表 (`purchase_order_item`)."""

    __tablename__ = "purchase_order_item"
    __table_args__ = (
        Index("idx_poi_company_po", "company_id", "purchase_id"),
        Index("idx_poi_company_sku", "company_id", "sku_id"),
    )

    purchase_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    quote_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    total_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    inbound_qty: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True, default=Decimal("0.0000")
    )
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
