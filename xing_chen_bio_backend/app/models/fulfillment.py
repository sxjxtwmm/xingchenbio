"""Fulfillment models strictly mapped 1:1 to delivery_note/item, sales_return_note/item, sample_order/item."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import (
    DeliveryStatus,
    DeliveryType,
    LogisticsSubscribeStatus,
    LogisticsTransitState,
    ReturnStatus,
    SampleStatus,
)
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class DeliveryNote(BaseModel, TimestampMixin, SoftDeleteMixin):
    """发货单主表 (`delivery_note`)."""

    __tablename__ = "delivery_note"
    __table_args__ = (
        UniqueConstraint("delivery_no", "deleted_at", name="uk_dn_company_no"),
        Index("idx_dn_company_order", "order_id"),
        Index("idx_dn_company_tracking", "tracking_no"),
        Index("idx_dn_company_warehouse_status", "warehouse_id", "status"),
        Index("idx_dn_company_supplier_status", "supplier_id", "status"),
        CheckConstraint(
            "delivery_type IN ('SELF', 'DROP_SHIP') "
            "AND (delivery_type != 'DROP_SHIP' OR warehouse_id = 0) "
            "AND (delivery_type != 'SELF' OR warehouse_id > 0)",
            name="chk_dn_type_wh",
        ),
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


class DeliveryItem(BaseModel, CreatedOnlyMixin):
    """发货单明细表 (`delivery_item`, 无 deleted_at / updated_at)."""

    __tablename__ = "delivery_item"
    __table_args__ = (
        Index("idx_di_company_warehouse_delivery", "warehouse_id", "delivery_id"),
        Index("idx_di_company_item", "order_item_id"),
        Index("idx_di_company_delivery", "delivery_id"),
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


class SalesReturnNote(BaseModel, TimestampMixin, SoftDeleteMixin):
    """销售退货入库单 (`sales_return_note`)."""

    __tablename__ = "sales_return_note"
    __table_args__ = (
        UniqueConstraint("return_no", "deleted_at", name="uk_srn_company_no"),
        Index("idx_return_company_order", "order_id"),
        Index("idx_return_company_warehouse_status", "warehouse_id", "status"),
        Index("idx_return_company_customer", "customer_id"),
        Index("idx_return_company_shop_status", "shop_id", "status"),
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


class SalesReturnItem(BaseModel, TimestampMixin):
    """退货商品明细表 (`sales_return_item`, 无 deleted_at)."""

    __tablename__ = "sales_return_item"
    __table_args__ = (
        Index("idx_sri_company_warehouse_return", "warehouse_id", "return_id"),
        Index("idx_sri_company_item", "order_item_id"),
        Index("idx_sri_company_return", "return_id"),
        Index("idx_sri_company_batch", "batch_id"),
        CheckConstraint(
            "return_qty > 0 AND (actual_qty IS NULL OR actual_qty >= 0) "
            "AND return_type IN (1, 2) AND quality_status IN (1, 2, 3, 4) "
            "AND (return_type != 2 OR actual_qty IS NULL OR actual_qty = 0)",
            name="chk_sri_invariants",
        ),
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


class SalesReturnDisposition(BaseModel, CreatedOnlyMixin):
    """退货质检处置明细 (`sales_return_disposition`，只增不改的质检台账)。

    收货质检(RECEIVED -> STORED)时，同一退货行可按数量拆分为多条处置：
    良品回库 / 次品隔离 / 报废销毁；过期由库存服务自动判定为过期隔离。
    order_qty 以退货单单位计量，stock_qty 为换算到库存基准单位后的数量。
    """

    __tablename__ = "sales_return_disposition"
    __table_args__ = (
        Index("idx_srd_return", "return_id"),
        Index("idx_srd_return_item", "return_item_id"),
        Index("idx_srd_batch", "batch_id"),
        Index("idx_srd_oi_quality", "order_item_id", "quality_status"),
        CheckConstraint(
            "order_qty > 0 AND stock_qty >= 0 AND quality_status IN (1, 2, 3, 4)",
            name="chk_srd_invariants",
        ),
    )

    return_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    return_item_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    order_item_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    batch_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    quality_status: Mapped[int] = mapped_column(UTinyInt, nullable=False)
    order_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    stock_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    target_batch_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    operator_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)


class SampleOrder(BaseModel, TimestampMixin, SoftDeleteMixin):
    """客户打样申请表 (`sample_order`)."""

    __tablename__ = "sample_order"
    __table_args__ = (
        UniqueConstraint("sample_no", "deleted_at", name="uk_so_company_no"),
        Index("idx_sample_company_customer", "customer_id"),
        Index("idx_sample_company_warehouse", "warehouse_id"),
        Index("idx_sample_company_shop_status", "shop_id", "status"),
        Index("idx_sample_company_tracking", "tracking_no"),
        Index("idx_sample_company_employee", "employee_id"),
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


class SampleItem(BaseModel, CreatedOnlyMixin):
    """打样单明细表 (`sample_item`, 无 deleted_at / updated_at)."""

    __tablename__ = "sample_item"
    __table_args__ = (
        Index("idx_si_company_order", "sample_order_id"),
        Index("idx_si_company_sku", "sku_id"),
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


class LogisticsTrace(BaseModel, TimestampMixin):
    """标准化物流路由快照表 (`logistics_trace`), 按 (carrier_code, tracking_no) 去重共享."""

    __tablename__ = "logistics_trace"
    __table_args__ = (
        UniqueConstraint("carrier_code", "tracking_no", name="uk_lt_carrier_tracking"),
        Index("idx_lt_tracking_no", "tracking_no"),
        Index("idx_lt_poll_queue", "is_terminal", "next_poll_at"),
        CheckConstraint(
            "transit_state IN ('UNKNOWN', 'PENDING_PICKUP', 'IN_TRANSIT', "
            "'OUT_FOR_DELIVERY', 'SIGNED', 'EXCEPTION', 'RETURNED')",
            name="chk_lt_state",
        ),
        CheckConstraint("is_terminal IN (0, 1)", name="chk_lt_terminal"),
    )

    carrier_code: Mapped[str] = mapped_column(String(32), nullable=False)
    carrier_name: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    tracking_no: Mapped[str] = mapped_column(String(64), nullable=False)
    phone_tail: Mapped[str | None] = mapped_column(String(16), nullable=True, default="")
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    transit_state: Mapped[str] = mapped_column(
        String(24), nullable=False, default=LogisticsTransitState.UNKNOWN.value
    )
    latest_context: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    latest_location: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    latest_node_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    traces_json: Mapped[str | None] = mapped_column(Text, nullable=True, default="[]")
    is_terminal: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=0)
    subscribe_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=LogisticsSubscribeStatus.NONE.value
    )
    last_queried_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_poll_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    poll_fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
