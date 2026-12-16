"""Fulfillment models strictly mapped 1:1 to delivery_note/item, sales_return_note/item, sample_order/item."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import DeliveryStatus, DeliveryType, ReturnStatus, SampleStatus
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SoftDeleteMixin,
    TenantMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class DeliveryNote(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """发货单主表 (`delivery_note`)."""

    __tablename__ = "delivery_note"
    __table_args__ = (
        UniqueConstraint("company_id", "delivery_no", "deleted_at", name="uk_dn_company_no"),
        Index("idx_dn_company_order", "company_id", "order_id"),
        Index("idx_dn_company_tracking", "company_id", "tracking_no"),
        Index("idx_dn_company_warehouse_status", "company_id", "warehouse_id", "status"),
        Index("idx_dn_company_supplier_status", "company_id", "supplier_id", "status"),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    delivery_no: Mapped[str] = mapped_column(String(32), nullable=False)
    order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    logistics_company: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    tracking_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    shipping_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    status: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=DeliveryStatus.PENDING.value
    )
    delivery_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=DeliveryType.SELF.value
    )
    supplier_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    ship_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sign_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DeliveryItem(BaseModel, TenantMixin, CreatedOnlyMixin):
    """发货单明细表 (`delivery_item`, 无 deleted_at / updated_at)."""

    __tablename__ = "delivery_item"
    __table_args__ = (
        Index("idx_di_company_warehouse_delivery", "company_id", "warehouse_id", "delivery_id"),
        Index("idx_di_company_item", "company_id", "order_item_id"),
        Index("idx_di_company_delivery", "company_id", "delivery_id"),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    delivery_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    order_item_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sku_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    order_fulfill_qty: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")


class SalesReturnNote(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """销售退货入库单 (`sales_return_note`)."""

    __tablename__ = "sales_return_note"
    __table_args__ = (
        UniqueConstraint("company_id", "return_no", "deleted_at", name="uk_srn_company_no"),
        Index("idx_return_company_order", "company_id", "order_id"),
        Index("idx_return_company_warehouse_status", "company_id", "warehouse_id", "status"),
        Index("idx_return_company_customer", "company_id", "customer_id"),
        Index("idx_return_company_shop_status", "company_id", "shop_id", "status"),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    return_no: Mapped[str] = mapped_column(String(32), nullable=False)
    order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    customer_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    status: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=ReturnStatus.APPLY.value
    )
    logistics_company: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    tracking_no: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    return_reason: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")


class SalesReturnItem(BaseModel, TenantMixin, TimestampMixin):
    """退货商品明细表 (`sales_return_item`, 无 deleted_at)."""

    __tablename__ = "sales_return_item"
    __table_args__ = (
        Index("idx_sri_company_warehouse_return", "company_id", "warehouse_id", "return_id"),
        Index("idx_sri_company_item", "company_id", "order_item_id"),
        Index("idx_sri_company_return", "company_id", "return_id"),
        Index("idx_sri_company_batch", "company_id", "batch_id"),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    return_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    order_item_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    batch_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    return_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    actual_qty: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True, default=Decimal("0.0000")
    )
    return_type: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    quality_status: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=1)


class SampleOrder(BaseModel, TenantMixin, TimestampMixin, SoftDeleteMixin):
    """客户打样申请表 (`sample_order`)."""

    __tablename__ = "sample_order"
    __table_args__ = (
        UniqueConstraint("company_id", "sample_no", "deleted_at", name="uk_so_company_no"),
        Index("idx_sample_company_customer", "company_id", "customer_id"),
        Index("idx_sample_company_warehouse", "company_id", "warehouse_id"),
        Index("idx_sample_company_shop_status", "company_id", "shop_id", "status"),
        Index("idx_sample_company_tracking", "company_id", "tracking_no"),
        Index("idx_sample_company_employee", "company_id", "employee_id"),
    )

    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sample_no: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    employee_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    consignee: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    consignee_phone: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    consignee_address: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    status: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=SampleStatus.INIT.value
    )
    sample_fee: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2), nullable=True, default=Decimal("0.00")
    )
    shipping_fee: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 2), nullable=True, default=Decimal("0.00")
    )
    logistics_company: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    tracking_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")


class SampleItem(BaseModel, TenantMixin, CreatedOnlyMixin):
    """打样单明细表 (`sample_item`, 无 deleted_at / updated_at)."""

    __tablename__ = "sample_item"
    __table_args__ = (
        Index("idx_si_company_order", "company_id", "sample_order_id"),
        Index("idx_si_company_sku", "company_id", "sku_id"),
    )

    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sample_order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    batch_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    sample_fee: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
