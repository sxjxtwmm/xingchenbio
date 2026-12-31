"""add customer follow-up tracking enhancement columns

Revision ID: 0014_followup_enhancements
Revises: 0013_refund_applicant_columns
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0014_followup_enhancements"
down_revision = "0013_refund_applicant_columns"
branch_labels = None
depends_on = None

_UBIGINT = (
    sa.BigInteger()
    .with_variant(mysql.BIGINT(unsigned=True), "mysql")
    .with_variant(sa.Integer, "sqlite")
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("customer"):
        cust_cols = {c["name"] for c in insp.get_columns("customer")}
        if "expected_amount" not in cust_cols:
            op.add_column("customer", sa.Column("expected_amount", sa.Numeric(14, 2), nullable=True))
        if "lost_reason" not in cust_cols:
            op.add_column(
                "customer",
                sa.Column("lost_reason", sa.String(50), nullable=True, server_default=""),
            )

    if insp.has_table("customer_follow_up"):
        fu_cols = {c["name"] for c in insp.get_columns("customer_follow_up")}
        if "contact_id" not in fu_cols:
            op.add_column("customer_follow_up", sa.Column("contact_id", _UBIGINT, nullable=True))
        if "expected_amount" not in fu_cols:
            op.add_column(
                "customer_follow_up",
                sa.Column("expected_amount", sa.Numeric(14, 2), nullable=True),
            )
        if "lost_reason" not in fu_cols:
            op.add_column(
                "customer_follow_up",
                sa.Column("lost_reason", sa.String(50), nullable=True, server_default=""),
            )
        if "manager_comment" not in fu_cols:
            op.add_column(
                "customer_follow_up",
                sa.Column("manager_comment", sa.String(500), nullable=True, server_default=""),
            )
        if "commented_by" not in fu_cols:
            op.add_column("customer_follow_up", sa.Column("commented_by", _UBIGINT, nullable=True))
        if "commented_at" not in fu_cols:
            op.add_column("customer_follow_up", sa.Column("commented_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("customer_follow_up"):
        fu_cols = {c["name"] for c in insp.get_columns("customer_follow_up")}
        for col in (
            "commented_at",
            "commented_by",
            "manager_comment",
            "lost_reason",
            "expected_amount",
            "contact_id",
        ):
            if col in fu_cols:
                op.drop_column("customer_follow_up", col)

    if insp.has_table("customer"):
        cust_cols = {c["name"] for c in insp.get_columns("customer")}
        for col in ("lost_reason", "expected_amount"):
            if col in cust_cols:
                op.drop_column("customer", col)
