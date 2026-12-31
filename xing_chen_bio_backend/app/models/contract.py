from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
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
    ContractFreightPayer,
    ContractSettlementType,
    ContractStatus,
    ContractTaxMode,
)
from app.models.base import (
    BaseModel,
    SoftDeleteMixin,
    TimestampMixin,
    UBigInt,
    UTinyInt,
)


class ContractTemplate(BaseModel, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "contract_template"
    __table_args__ = (
        UniqueConstraint("template_code", "deleted_at", name="uk_ct_tpl_code"),
        Index("idx_ct_tpl_dir_type", "direction", "contract_type", "status"),
        CheckConstraint("direction IN ('SALES', 'PURCHASE')", name="chk_ct_tpl_direction"),
        CheckConstraint(
            "contract_type IN ('SPOT', 'MONTHLY', 'FRAMEWORK')",
            name="chk_ct_tpl_type",
        ),
    )

    template_code: Mapped[str] = mapped_column(String(64), nullable=False)
    template_name: Mapped[str] = mapped_column(String(128), nullable=False)
    direction: Mapped[str] = mapped_column(String(20), nullable=False)
    contract_type: Mapped[str] = mapped_column(String(20), nullable=False)
    title_text: Mapped[str] = mapped_column(String(255), nullable=False)
    default_tax_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ContractTaxMode.TAX_INCLUDED_13.value
    )
    clauses_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_default: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=0)
    status: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=1)
    created_by: Mapped[int | None] = mapped_column(UBigInt, nullable=True)


class Contract(BaseModel, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "contract"
    __table_args__ = (
        UniqueConstraint("contract_no", "deleted_at", name="uk_ct_contract_no"),
        Index("idx_ct_dir_status_ctime", "direction", "status", "created_at"),
        Index("idx_ct_customer", "customer_id"),
        Index("idx_ct_supplier", "supplier_id"),
        Index("idx_ct_shop", "shop_id"),
        Index("idx_ct_employee", "employee_id"),
        Index("idx_ct_source_order", "source_order_id"),
        Index("idx_ct_source_purchase", "source_purchase_id"),
        CheckConstraint("direction IN ('SALES', 'PURCHASE')", name="chk_ct_direction"),
        CheckConstraint(
            "contract_type IN ('SPOT', 'MONTHLY', 'FRAMEWORK')",
            name="chk_ct_type",
        ),
        CheckConstraint(
            "(direction = 'SALES' AND customer_id IS NOT NULL AND supplier_id IS NULL) "
            "OR (direction = 'PURCHASE' AND supplier_id IS NOT NULL AND customer_id IS NULL)",
            name="chk_ct_party_dir",
        ),
        CheckConstraint(
            "total_qty >= 0 AND total_amount >= 0 AND tax_rate >= 0 AND tax_rate <= 100",
            name="chk_ct_amounts_nonneg",
        ),
    )

    contract_no: Mapped[str] = mapped_column(String(64), nullable=False)
    direction: Mapped[str] = mapped_column(String(20), nullable=False)
    contract_type: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    template_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ContractStatus.DRAFT.value
    )

    customer_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    contact_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    shop_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    entity_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    employee_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    source_order_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    source_purchase_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)

    sign_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    sign_place: Mapped[str | None] = mapped_column(String(128), nullable=True, default="")
    tax_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ContractTaxMode.TAX_INCLUDED_13.value
    )
    tax_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("13.00")
    )
    settlement_type: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ContractSettlementType.PREPAID.value
    )
    deposit_ratio: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    monthly_due_day: Mapped[int | None] = mapped_column(UTinyInt, nullable=True)
    freight_payer: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ContractFreightPayer.SELLER.value
    )
    delivery_days: Mapped[int | None] = mapped_column(Integer, nullable=True, default=3)
    delivery_address: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    delivery_contact: Mapped[str | None] = mapped_column(String(50), nullable=True, default="")
    delivery_phone: Mapped[str | None] = mapped_column(String(32), nullable=True, default="")

    total_qty: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), nullable=False, default=Decimal("0.0000")
    )
    total_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal("0.00")
    )
    total_amount_cn: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default="零元整"
    )

    party_a_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    party_b_snapshot_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    clauses_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    clauses_modified: Mapped[int] = mapped_column(UTinyInt, nullable=False, default=0)
    approval_required_reasons: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=""
    )

    submitted_by: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    submitted_user_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    signed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    signed_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    signed_file_path: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    signed_file_mime: Mapped[str | None] = mapped_column(String(64), nullable=True, default="")
    signed_file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)

    void_reason: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    voided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, default="")
    created_by: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    created_user_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)


class ContractItem(BaseModel, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "contract_item"
    __table_args__ = (
        Index("idx_cti_contract", "contract_id"),
        Index("idx_cti_sku", "sku_id"),
        CheckConstraint("quantity > 0", name="chk_cti_qty_pos"),
        CheckConstraint(
            "unit_price >= 0 AND line_amount >= 0",
            name="chk_cti_price_nonneg",
        ),
    )

    contract_id: Mapped[int] = mapped_column(UBigInt, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    sku_id: Mapped[int | None] = mapped_column(UBigInt, nullable=True)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    spec_text: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    package_size: Mapped[str | None] = mapped_column(String(100), nullable=True, default="")
    unit: Mapped[str] = mapped_column(String(20), nullable=False, default="kg")
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    line_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    quality_standard: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
    item_remark: Mapped[str | None] = mapped_column(String(255), nullable=True, default="")
