"""order_item add line_type / line_reason for gift-sample-comp lines

Revision ID: 0003_order_item_line_type
Revises: 0002_settle_batch
Create Date: 2026-12-22

背景：
成交单随货搭赠的样品/赠品/客诉赔偿此前只能录成 0 元普通行，无法区分性质、
无法归集赠品成本，也缺少原因与审计。现新增：
- line_type: NORMAL/GIFT/SAMPLE/COMP，存量行默认 NORMAL；
- line_reason: 非普通行必填的原因（应用层校验），最长 255。

赠品行单价/金额为 0、不计应收，但数量照常扣库存、成本快照照记。
全新库由 sql/00_schema_xing_chen_bio.sql 直接包含本字段；
本迁移仅用于已存在的单租户开发/测试库增量升级。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_order_item_line_type"
down_revision = "0002_settle_batch"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("order_item")}
    if "line_type" not in cols:
        op.add_column(
            "order_item",
            sa.Column(
                "line_type",
                sa.String(length=20),
                nullable=False,
                server_default="NORMAL",
                comment="明细类型：NORMAL正常销售/GIFT随货赠品/SAMPLE随单样品/COMP赔偿补发",
            ),
        )
    if "line_reason" not in cols:
        op.add_column(
            "order_item",
            sa.Column(
                "line_reason",
                sa.String(length=255),
                nullable=True,
                comment="赠品/样品/赔偿原因（非普通行必填，用于审计与费用归集）",
            ),
        )


def downgrade() -> None:
    op.drop_column("order_item", "line_reason")
    op.drop_column("order_item", "line_type")
