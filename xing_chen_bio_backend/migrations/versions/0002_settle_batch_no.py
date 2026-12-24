"""add order_payment.settle_batch_no for monthly settlement grouping

Revision ID: 0002_settle_batch
Revises: 0001_single_tenant
Create Date: 2026-12-22

背景：
月结核销一笔收款按 FIFO 分摊到多张订单，会生成多条 order_payment。
原先所有行共用同一个 third_party_no，与唯一约束冲突；现改为：
- third_party_no 存唯一子流水号（原流水号-001/002...）；
- settle_batch_no 存原始流水号/核销批次号，供查重与对账。

全新库由 sql/00_schema_xing_chen_bio.sql 直接包含本字段；
本迁移仅用于已存在的单租户开发/测试库增量升级。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_settle_batch"
down_revision = "0001_single_tenant"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("order_payment")}
    if "settle_batch_no" not in cols:
        op.add_column(
            "order_payment",
            sa.Column(
                "settle_batch_no",
                sa.String(length=64),
                nullable=True,
                comment="核销批次号/原始收款流水号；一次月结核销分摊多行时共享",
            ),
        )
    indexes = {i["name"] for i in insp.get_indexes("order_payment")}
    if "idx_pay_settle_batch" not in indexes:
        op.create_index(
            "idx_pay_settle_batch", "order_payment", ["settle_batch_no"], unique=False
        )


def downgrade() -> None:
    op.drop_index("idx_pay_settle_batch", table_name="order_payment")
    op.drop_column("order_payment", "settle_batch_no")
