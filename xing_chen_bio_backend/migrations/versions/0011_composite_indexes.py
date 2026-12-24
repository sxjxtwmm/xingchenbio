"""composite indexes for reporting / finance hot paths

Revision ID: 0011_composite_indexes
Revises: 0010_finance_approve_perm
Create Date: 2026-12-23

背景：
审计 P2 指出以下高频查询缺少复合索引，数据量增长后会退化为全表扫描：
- 赠品报表按 order_item(line_type, deleted_at) 过滤；
- 财务退款按 refund(order_id, status) / refund(status, refund_time) 汇总；
- 收款核销按 order_payment(order_id, status) 过滤；
- 月结出账按 order_info(settlement_type, statement_id, created_at) 拉取；
- COGS 按 sales_return_disposition(order_item_id, quality_status) 聚合良品成本。

本迁移在 MySQL / SQLite 增量库上幂等创建缺失的复合索引，不修改任何数据。
全新库由 sql/00_schema_xing_chen_bio.sql 直接包含。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011_composite_indexes"
down_revision = "0010_finance_approve_perm"
branch_labels = None
depends_on = None

_INDEXES: list[tuple[str, str, list[str]]] = [
    ("idx_oi_line_type_deleted", "order_item", ["line_type", "deleted_at"]),
    ("idx_refund_order_status", "refund", ["order_id", "status"]),
    ("idx_refund_status_time", "refund", ["status", "refund_time"]),
    ("idx_op_order_status", "order_payment", ["order_id", "status"]),
    (
        "idx_order_settle_stmt_created",
        "order_info",
        ["settlement_type", "statement_id", "created_at"],
    ),
    ("idx_srd_oi_quality", "sales_return_disposition", ["order_item_id", "quality_status"]),
]


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for index_name, table_name, columns in _INDEXES:
        if not insp.has_table(table_name):
            continue
        existing = {idx["name"] for idx in insp.get_indexes(table_name)}
        if index_name not in existing:
            op.create_index(index_name, table_name, columns)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    for index_name, table_name, _columns in reversed(_INDEXES):
        if not insp.has_table(table_name):
            continue
        existing = {idx["name"] for idx in insp.get_indexes(table_name)}
        if index_name in existing:
            op.drop_index(index_name, table_name=table_name)