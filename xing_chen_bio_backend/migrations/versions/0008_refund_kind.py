"""refund kind classification (P3-7)

Revision ID: 0008_refund_kind
Revises: 0007_order_reissue_source
Create Date: 2026-12-23

背景（2026-12-23）：
财务退款需要区分退数量类（实物退货 / 仅退款不补发）与不涉及数量的差价、赔偿类，
便于财务分类、报表统计，并与订单可发数量口径核对。refund 表新增 refund_kind：
RETURN_GOODS / REFUND_ONLY_QTY / PRICE_DIFF / COMPENSATION / OTHER。

历史数据回填：
- 关联退货单且含实物退货明细(return_type=1) -> RETURN_GOODS；
- 其余关联退货单且含仅退款明细(return_type=2) -> REFUND_ONLY_QTY；
- 无退货单或无法判定 -> OTHER（server_default）。

注意：本期订单可发数量仍由 sales_return_item 数量驱动，refund_kind 仅为财务分类，
不改变库存/可发量扣减逻辑。全新库由 sql/00_schema_xing_chen_bio.sql 直接包含。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_refund_kind"
down_revision = "0007_order_reissue_source"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("refund")}
    if "refund_kind" not in cols:
        op.add_column(
            "refund",
            sa.Column(
                "refund_kind",
                sa.String(length=32),
                nullable=False,
                server_default="OTHER",
                comment="退款性质：RETURN_GOODS/REFUND_ONLY_QTY/PRICE_DIFF/COMPENSATION/OTHER",
            ),
        )

    # 含实物退货明细的退款 -> 退货退款
    op.execute(
        """
        UPDATE refund
        SET refund_kind = 'RETURN_GOODS'
        WHERE return_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM sales_return_item sri
              WHERE sri.return_id = refund.return_id
                AND sri.return_type = 1
          )
        """
    )
    # 其余关联退货单且为仅退款明细的 -> 仅退款（数量类）
    op.execute(
        """
        UPDATE refund
        SET refund_kind = 'REFUND_ONLY_QTY'
        WHERE return_id IS NOT NULL
          AND refund_kind = 'OTHER'
          AND EXISTS (
              SELECT 1 FROM sales_return_item sri
              WHERE sri.return_id = refund.return_id
                AND sri.return_type = 2
          )
        """
    )

    indexes = {i["name"] for i in insp.get_indexes("refund")}
    if "idx_refund_kind" not in indexes:
        op.create_index("idx_refund_kind", "refund", ["refund_kind"])


def downgrade() -> None:
    op.drop_index("idx_refund_kind", table_name="refund")
    op.drop_column("refund", "refund_kind")
