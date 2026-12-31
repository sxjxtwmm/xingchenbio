"""Purchase models strictly mapped 1:1 to `purchase_order` and `purchase_order_item`."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from datetime import datetime

from sqlalchemy import Date, DateTime, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.constants import (
    PurchaseReturnStatus,
    PurchaseStatus,
    SupplierClaimStatus,
)
from app.models.base import (
    BaseModel,
    CreatedOnlyMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class PurchaseOrder(BaseModel, TimestampMixin, SoftDeleteMixin):
    """采购订单主表 (`purchase_order`)."""

    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("purchase_no", "deleted_at", name="uk_po_company_purchaseno"),
        Index("idx_po_company_supplier", "supplier_id"),
        Index("idx_po_company_employee", "employee_id"),
        Index("idx_po_company_status_ctime", "status", "created_at"),
        Index("idx_po_contract", "contract_id"),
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
    contract_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)


class PurchaseOrderItem(BaseModel, TimestampMixin, SoftDeleteMixin):
    """采购订单明细表 (`purchase_order_item`)."""

    __tablename__ = "purchase_order_item"
    __table_args__ = (
        Index("idx_poi_company_po", "purchase_id"),
        Index("idx_poi_company_sku", "sku_id"),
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


class PurchaseReturnOrder(BaseModel, TimestampMixin, SoftDeleteMixin):
    """退供应商单主表 (`purchase_return_order`).

    状态机：PENDING_APPROVAL -> APPROVED -> SHIPPED -> RECEIVED -> CLOSED；
    审批驳回 REJECTED；出库前可 CANCELLED。实际出库扣库存在 SHIPPED 时发生。
    """

    __tablename__ = "purchase_return_order"
    __table_args__ = (
        UniqueConstraint("return_no", "deleted_at", name="uk_pro_return_no"),
        Index("idx_pro_supplier", "supplier_id"),
        Index("idx_pro_po", "purchase_order_id"),
        Index("idx_pro_status_ctime", "status", "created_at"),
    )

    return_no: Mapped[str] = mapped_column(String(32), nullable=False)
    supplier_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    warehouse_id: Mapped[int] = mapped_column(UBigInt, nullable=False, default=0)
    purchase_order_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PurchaseReturnStatus.PENDING_APPROVAL.value
    )
    return_reason: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    logistics_company: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    tracking_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    receive_remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    status_remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    total_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    total_cost_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    approver_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    shipper_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    receiver_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")


class PurchaseReturnItem(BaseModel, TimestampMixin, SoftDeleteMixin):
    """退供应商单明细 (`purchase_return_item`)，按指定批次退货并固化成本快照。"""

    __tablename__ = "purchase_return_item"
    __table_args__ = (
        Index("idx_pri_return", "return_id"),
        Index("idx_pri_sku", "sku_id"),
        Index("idx_pri_batch", "batch_id"),
    )

    return_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    purchase_item_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    sku_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    batch_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    stock_qty: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    cost_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")


class SupplierClaim(BaseModel, TimestampMixin, SoftDeleteMixin):
    """供应商索赔/扣款台账 (`supplier_claim`)。

    可关联退供单（先退货后索赔）或采购单（货不退仅折价/质量扣款），
    也可两者都不关联（手工索赔）。settled_amount 累计核销，支持分次。
    """

    __tablename__ = "supplier_claim"
    __table_args__ = (
        UniqueConstraint("claim_no", "deleted_at", name="uk_sc_claim_no"),
        Index("idx_sc_supplier_status", "supplier_id", "status"),
        Index("idx_sc_return", "purchase_return_id"),
        Index("idx_sc_po", "purchase_order_id"),
    )

    claim_no: Mapped[str] = mapped_column(String(32), nullable=False)
    supplier_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    purchase_return_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    purchase_order_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    claim_type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    settled_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=SupplierClaimStatus.OPEN.value
    )
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    operator_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SupplierClaimSettlement(BaseModel, CreatedOnlyMixin):
    """索赔核销/扣款流水 (`supplier_claim_settlement`)，只增不改。"""

    __tablename__ = "supplier_claim_settlement"
    __table_args__ = (Index("idx_scs_claim", "claim_id"),)

    claim_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    ref_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    operator_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
