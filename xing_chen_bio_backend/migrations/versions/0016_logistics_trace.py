"""add logistics_trace snapshot table for delivery routing and tracking

Revision ID: 0016_logistics_trace
Revises: 0015_contracts
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0016_logistics_trace"
down_revision = "0015_contracts"
branch_labels = None
depends_on = None

_PKINT = (
    sa.BigInteger()
    .with_variant(mysql.BIGINT(unsigned=True), "mysql")
    .with_variant(sa.Integer, "sqlite")
)
_UTINYINT = sa.SmallInteger().with_variant(mysql.TINYINT(unsigned=True), "mysql")


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("logistics_trace"):
        op.create_table(
            "logistics_trace",
            sa.Column("id", _PKINT, primary_key=True, autoincrement=True),
            sa.Column("carrier_code", sa.String(32), nullable=False),
            sa.Column("carrier_name", sa.String(50), nullable=False, server_default=""),
            sa.Column("tracking_no", sa.String(64), nullable=False),
            sa.Column("phone_tail", sa.String(16), nullable=True, server_default=""),
            sa.Column("provider", sa.String(32), nullable=False, server_default=""),
            sa.Column("transit_state", sa.String(24), nullable=False, server_default="UNKNOWN"),
            sa.Column("latest_context", sa.String(500), nullable=True, server_default=""),
            sa.Column("latest_location", sa.String(100), nullable=True, server_default=""),
            sa.Column("latest_node_time", sa.DateTime(), nullable=True),
            sa.Column("signed_at", sa.DateTime(), nullable=True),
            sa.Column("traces_json", sa.Text(), nullable=True),
            sa.Column("is_terminal", _UTINYINT, nullable=False, server_default="0"),
            sa.Column("subscribe_status", sa.String(20), nullable=False, server_default="NONE"),
            sa.Column("last_queried_at", sa.DateTime(), nullable=True),
            sa.Column("next_poll_at", sa.DateTime(), nullable=True),
            sa.Column("poll_fail_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.String(255), nullable=True, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.UniqueConstraint("carrier_code", "tracking_no", name="uk_lt_carrier_tracking"),
            sa.CheckConstraint(
                "transit_state IN ('UNKNOWN', 'PENDING_PICKUP', 'IN_TRANSIT', "
                "'OUT_FOR_DELIVERY', 'SIGNED', 'EXCEPTION', 'RETURNED')",
                name="chk_lt_state",
            ),
            sa.CheckConstraint("is_terminal IN (0, 1)", name="chk_lt_terminal"),
        )
        op.create_index("idx_lt_tracking_no", "logistics_trace", ["tracking_no"])
        op.create_index(
            "idx_lt_poll_queue", "logistics_trace", ["is_terminal", "next_poll_at"]
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("logistics_trace"):
        op.drop_table("logistics_trace")
