"""add refund applicant columns for maker-checker guard (A-09)

Revision ID: 0013_refund_applicant_columns
Revises: 0012_erp_invariant_checks
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0013_refund_applicant_columns"
down_revision = "0012_erp_invariant_checks"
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
    if not insp.has_table("refund"):
        return
    cols = {c["name"] for c in insp.get_columns("refund")}
    if "created_by" not in cols:
        op.add_column("refund", sa.Column("created_by", _UBIGINT, nullable=True))
    if "created_user_id" not in cols:
        op.add_column("refund", sa.Column("created_user_id", _UBIGINT, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if not insp.has_table("refund"):
        return
    cols = {c["name"] for c in insp.get_columns("refund")}
    if "created_user_id" in cols:
        op.drop_column("refund", "created_user_id")
    if "created_by" in cols:
        op.drop_column("refund", "created_by")
