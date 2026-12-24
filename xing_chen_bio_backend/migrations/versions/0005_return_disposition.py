"""sales_return_disposition quality inspection split ledger

Revision ID: 0005_return_disposition
Revises: 0004_revoke_sales_ship
Create Date: 2026-12-23

背景：
质量退货在客户寄回、仓管收货质检后才能判定良品/次品/报废，且同一退货行
可能只有部分数量异常。原 sales_return_item 一行只能有一个 quality_status，
且结论在建退货单时就要填写。现新增只增不改的质检处置台账：
- 收货质检(RECEIVED -> STORED)时按数量拆分多条处置；
- order_qty 为退货单单位数量，stock_qty 为换算到库存基准单位数量；
- target_batch_id 记录良品原批次/次品隔离批次/报废原批次。

全新库由 sql/00_schema_xing_chen_bio.sql 直接包含本表；
本迁移仅用于已存在的单租户开发/测试库增量升级。
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import mysql
from alembic import op

revision = "0005_return_disposition"
down_revision = "0004_revoke_sales_ship"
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
    if not insp.has_table("sales_return_disposition"):
        op.create_table(
            "sales_return_disposition",
            sa.Column("id", _UBIGINT, autoincrement=True, nullable=False),
            sa.Column("return_id", _UBIGINT, nullable=False),
            sa.Column("return_item_id", _UBIGINT, nullable=False),
            sa.Column("order_item_id", _UBIGINT, nullable=False),
            sa.Column("warehouse_id", _UBIGINT, nullable=False, server_default="0"),
            sa.Column("batch_id", _UBIGINT, nullable=True),
            sa.Column("quality_status", sa.SmallInteger(), nullable=False),
            sa.Column("order_qty", sa.Numeric(14, 4), nullable=False),
            sa.Column("stock_qty", sa.Numeric(14, 4), nullable=False),
            sa.Column("target_batch_id", _UBIGINT, nullable=True),
            sa.Column("remark", sa.String(length=255), nullable=True, server_default=""),
            sa.Column("operator_id", _UBIGINT, nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(),
                nullable=True,
                server_default=sa.func.now(),
            ),
            sa.PrimaryKeyConstraint("id"),
            mysql_charset="utf8mb4",
            mysql_collate="utf8mb4_0900_ai_ci",
            comment="退货质检拆分处置台账",
        )
    indexes = {i["name"] for i in insp.get_indexes("sales_return_disposition")}
    if "idx_srd_return" not in indexes:
        op.create_index("idx_srd_return", "sales_return_disposition", ["return_id"])
    if "idx_srd_return_item" not in indexes:
        op.create_index("idx_srd_return_item", "sales_return_disposition", ["return_item_id"])
    if "idx_srd_batch" not in indexes:
        op.create_index("idx_srd_batch", "sales_return_disposition", ["batch_id"])


def downgrade() -> None:
    op.drop_index("idx_srd_batch", table_name="sales_return_disposition")
    op.drop_index("idx_srd_return_item", table_name="sales_return_disposition")
    op.drop_index("idx_srd_return", table_name="sales_return_disposition")
    op.drop_table("sales_return_disposition")
