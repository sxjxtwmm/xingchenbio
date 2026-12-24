"""after-sale reissue source links on order_info

Revision ID: 0007_order_reissue_source
Revises: 0006_purchase_return_claim
Create Date: 2026-12-23

背景（2026-12-23 老板确认）：
售后补发不另建单据，复用 0 元 COMP 订单行 + 现有发货/库存/成本/报表链路。
为可溯源、可统计同一退货的补发情况，order_info 增加：
- source_order_id：补发单关联的原销售订单；
- source_return_id：补发单关联的销售退货单（可空，货未退回的客诉补发可只挂原单）。

普通订单两列均为 NULL。全新库由 sql/00_schema_xing_chen_bio.sql 直接包含。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from alembic import op

revision = "0007_order_reissue_source"
down_revision = "0006_purchase_return_claim"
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
    cols = {c["name"] for c in insp.get_columns("order_info")}
    if "source_order_id" not in cols:
        op.add_column(
            "order_info",
            sa.Column("source_order_id", _UBIGINT, nullable=True),
        )
    if "source_return_id" not in cols:
        op.add_column(
            "order_info",
            sa.Column("source_return_id", _UBIGINT, nullable=True),
        )
    indexes = {i["name"] for i in insp.get_indexes("order_info")}
    if "idx_order_source_order" not in indexes:
        op.create_index("idx_order_source_order", "order_info", ["source_order_id"])
    if "idx_order_source_return" not in indexes:
        op.create_index("idx_order_source_return", "order_info", ["source_return_id"])


def downgrade() -> None:
    op.drop_index("idx_order_source_return", table_name="order_info")
    op.drop_index("idx_order_source_order", table_name="order_info")
    op.drop_column("order_info", "source_return_id")
    op.drop_column("order_info", "source_order_id")
