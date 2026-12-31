"""Order models strictly mapped 1:1 to order_info, order_item, order_item_batch, brush_order_cost."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import OrderChannel, OrderStatus, OrderType, SettlementType
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class OrderInfo(BaseModel, TimestampMixin, SoftDeleteMixin):
    """销售订单主表 (`order_info`)."""

    __tablename__ = "order_info"
    __table_args__ = (
        UniqueConstraint("order_no", "deleted_at", name="uk_order_company_no"),
        Index("idx_order_company_shop_status", "shop_id", "order_status"),
        Index("idx_order_company_platformno", "platform_order_no"),
        Index("idx_order_company_customer", "customer_id"),
        Index("idx_order_company_ctime", "created_at"),
        Index("idx_order_company_employee", "employee_id"),
        Index("idx_order_source_order", "source_order_id"),
        Index("idx_order_source_return", "source_return_id"),
        Index("idx_order_contract", "contract_id"),
        Index("idx_order_settle_stmt_created", "settlement_type", "statement_id", "created_at"),
    )

    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    order_channel: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=OrderChannel.ONLINE.value
    )
    platform_order_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    order_no: Mapped[str] = mapped_column(String(64), nullable=False)
    order_type: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=OrderType.NORMAL.value
    )
    customer_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    employee_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    consignee: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    consignee_phone: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    consignee_address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    pay_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    order_status: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=OrderStatus.PAID.value
    )
    pay_status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=1)
    settlement_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default=SettlementType.PREPAID.value
    )
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    statement_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True, index=True)
    is_exclude_stat: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=0)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    pay_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    delivery_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finish_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancel_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    shipping_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    # 售后 0 元补发单溯源：关联原销售单 / 销售退货单（普通订单为空）。
    source_order_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    source_return_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    contract_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)


class OrderItem(BaseModel, TimestampMixin, SoftDeleteMixin):
    """销售订单明细表 (`order_item`)."""

    __tablename__ = "order_item"
    __table_args__ = (
        Index("idx_oi_company_order", "order_id"),
        Index("idx_oi_company_sku", "sku_id"),
        Index("idx_oi_line_type_deleted", "line_type", "deleted_at"),
        CheckConstraint(
            "line_type IN ('NORMAL', 'GIFT', 'SAMPLE', 'COMP')",
            name="chk_oi_line_type",
        ),
        CheckConstraint("quantity > 0", name="chk_oi_qty_pos"),
        CheckConstraint("cost_price_snapshot >= 0", name="chk_oi_cost_nonneg"),
        CheckConstraint(
            "line_type = 'NORMAL' OR (unit_price = 0 AND total_price = 0)",
            name="chk_oi_free_line_zero_price",
        ),
    )

    order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    cost_price_snapshot: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    cost_source: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    total_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    line_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="NORMAL",
        server_default="NORMAL",
        comment="明细类型：NORMAL正常销售/GIFT随货赠品/SAMPLE随单样品/COMP赔偿补发",
    )
    line_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default="",
        comment="赠品/样品/赔偿原因（非普通行必填，用于审计与费用归集）",
    )


class OrderItemBatch(BaseModel, CreatedOnlyMixin):
    """订单出库批次关联表 (`order_item_batch`, 无 deleted_at / updated_at)."""

    __tablename__ = "order_item_batch"
    __table_args__ = (
        Index("idx_oib_company_item", "order_item_id"),
        Index("idx_oib_company_batch", "batch_id"),
        Index("idx_oib_company_delivery_item", "delivery_item_id"),
    )

    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    order_item_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    delivery_item_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    batch_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    cost_price: Mapped[Decimal | None] = mapped_column(
        Numeric(14, 4), nullable=True, default=Decimal("0.0000")
    )


class BrushOrderCost(BaseModel, TimestampMixin):
    """刷单运营费用表 (`brush_order_cost`, 无 deleted_at)."""

    __tablename__ = "brush_order_cost"
    __table_args__ = (
        UniqueConstraint("order_id", name="uk_boc_company_order"),
        Index("idx_boc_company_shop_pay", "shop_id", "pay_status"),
    )

    shop_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    principal_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    commission_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    shipping_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    total_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    pay_status: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=0)
    settled_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
