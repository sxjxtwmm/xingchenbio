"""refund approval fields (P2-5 / #31-B)

Revision ID: 0009_refund_approval
Revises: 0008_refund_kind
Create Date: 2026-12-23

大额退款复核状态机：refund.status 增加 PENDING/REJECTED（字符串列无需改类型），
并记录审批人、审批时间、审批/驳回意见。

- PENDING：已登记但未入账，不回写订单付款状态、不关闭退货单、不冲减账单；
- 审批通过 -> SUCCESS 并在审批事务内重新做金额终校后入账；
- 驳回 -> REJECTED，无资金副作用，退货单可重新发起退款。

是否进入审批由配置 REFUND_APPROVAL_THRESHOLD 控制，默认空=不启用，维持登记即入账。
全新库由 sql/00_schema_xing_chen_bio.sql 直接包含。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from alembic import op

revision = "0009_refund_approval"
down_revision = "0008_refund_kind"
branch_labels = None
depends_on = None

_UBIGINT = (
    sa.BigInteger()
    .with_variant(mysql.BIGINT(unsigned=True), "mysql")
    .with_variant(sa.Integer, "sqlite")
)


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("refund")}
    if "reviewed_by" not in cols:
        op.add_column("refund", sa.Column("reviewed_by", _UBIGINT, nullable=True))
    if "reviewed_at" not in cols:
        op.add_column("refund", sa.Column("reviewed_at", sa.DateTime(), nullable=True))
    if "review_remark" not in cols:
        op.add_column(
            "refund", sa.Column("review_remark", sa.String(length=255), nullable=True)
        )


def downgrade() -> None:
    op.drop_column("refund", "review_remark")
    op.drop_column("refund", "reviewed_at")
    op.drop_column("refund", "reviewed_by")
