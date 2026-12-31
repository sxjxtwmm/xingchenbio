"""Finance models strictly mapped 1:1 to `order_payment` and `refund`."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.core.constants import RefundKind, RefundStatus, StatementStatus
from app.models.base import (
    BaseModel,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class OrderPayment(BaseModel, TimestampMixin):
    """订单支付流水表 (`order_payment`, 永久留存无 deleted_at)."""

    __tablename__ = "order_payment"
    __table_args__ = (
        UniqueConstraint("pay_no", name="uk_pay_company_no"),
        UniqueConstraint("third_party_no", name="uk_pay_company_third"),
        Index("idx_pay_company_order", "order_id"),
        Index("idx_pay_company_time", "pay_time"),
        Index("idx_pay_settle_batch", "settle_batch_no"),
        Index("idx_op_order_status", "order_id", "status"),
        CheckConstraint("pay_amount > 0", name="chk_pay_amount_pos"),
    )

    pay_no: Mapped[str] = mapped_column(String(32), nullable=False)
    order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    pay_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    pay_method: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    pay_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[int | None] = mapped_column(UTinyInt, nullable=True, default=0)
    third_party_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    settle_batch_no: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None,
        comment="核销批次号/原始收款流水号；一次月结核销分摊多行时共享，子流水号存 third_party_no",
    )
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")

    @validates("third_party_no")
    def _normalize_third_party_no(self, _key: str, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None

    @validates("settle_batch_no")
    def _normalize_settle_batch_no(self, _key: str, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class Refund(BaseModel, TimestampMixin):
    """退款流水表 (`refund`, 永久留存无 deleted_at)."""

    __tablename__ = "refund"
    __table_args__ = (
        UniqueConstraint("refund_no", name="uk_refund_company_no"),
        UniqueConstraint("third_party_no", name="uk_refund_company_third"),
        Index("idx_refund_company_order", "order_id"),
        Index("idx_refund_company_return", "return_id"),
        Index("idx_refund_company_time", "refund_time"),
        Index("idx_refund_kind", "refund_kind"),
        Index("idx_refund_order_status", "order_id", "status"),
        Index("idx_refund_status_time", "status", "refund_time"),
        CheckConstraint("refund_amount > 0", name="chk_refund_amount_pos"),
    )

    refund_no: Mapped[str] = mapped_column(String(32), nullable=False)
    order_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    return_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    refund_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    refund_method: Mapped[str | None] = mapped_column(String(20), nullable=True, default="")
    refund_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=RefundStatus.PROCESSING.value
    )
    refund_kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=RefundKind.OTHER.value,
        server_default=RefundKind.OTHER.value,
        comment="退款性质：RETURN_GOODS/REFUND_ONLY_QTY/PRICE_DIFF/COMPENSATION/OTHER",
    )
    third_party_no: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    # 大额退款审核（P2-5 / #31-B）：PENDING -> SUCCESS/REJECTED 的复核留痕
    created_by: Mapped[int | None] = mapped_column(UBigInt, nullable=True, default=None)
    created_user_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True, default=None)
    reviewed_by: Mapped[int | None] = mapped_column(UBigInt, nullable=True, default=None)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    review_remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")

    @validates("third_party_no")
    def _normalize_third_party_no(self, _key: str, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None


class MonthlyStatement(BaseModel, TimestampMixin, SoftDeleteMixin):
    """月结对账单主表 (`monthly_statement`)."""

    __tablename__ = "monthly_statement"
    __table_args__ = (
        UniqueConstraint("statement_no", "deleted_at", name="uk_ms_company_no"),
        Index("idx_ms_company_customer_period", "customer_id", "period"),
        Index("idx_ms_company_status_due", "status", "due_date"),
        CheckConstraint(
            "total_amount >= 0 AND refund_amount >= 0 AND receivable_amount >= 0 "
            "AND paid_amount >= 0 AND unpaid_amount >= 0",
            name="chk_ms_amounts_nonneg",
        ),
    )

    statement_no: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_id: Mapped[int] = mapped_column(UBigInt, nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    order_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    refund_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    receivable_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    unpaid_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=StatementStatus.DRAFT.value
    )
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
