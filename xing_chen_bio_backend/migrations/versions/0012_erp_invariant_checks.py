"""enforce core ERP business invariants via SQL CHECK constraints

Revision ID: 0012_erp_invariant_checks
Revises: 0011_composite_indexes
Create Date: 2026-12-24

将核心业务不变量下沉到数据库层 CHECK 约束，替代散落的文档口头约定：
- order_item: line_type 枚举、数量 > 0、成本快照 >= 0、非 NORMAL 赠品/样品/赔偿行强制 0 应收；
- inventory_log: 结存守恒 after_qty = before_qty + change_qty 且非负；
- delivery_note: 自仓发货 warehouse_id > 0，供应商代发 DROP_SHIP 强制 warehouse_id = 0；
- sales_return_item / sales_return_disposition: 退货/质检数量与枚举边界，REFUND_ONLY 实入库量必须为 0；
- order_payment / refund / monthly_statement: 金额非负/正数约束。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_erp_invariant_checks"
down_revision = "0011_composite_indexes"
branch_labels = None
depends_on = None

_CHECKS: list[tuple[str, str, str]] = [
    (
        "order_item",
        "chk_oi_line_type",
        "line_type IN ('NORMAL', 'GIFT', 'SAMPLE', 'COMP')",
    ),
    ("order_item", "chk_oi_qty_pos", "quantity > 0"),
    ("order_item", "chk_oi_cost_nonneg", "cost_price_snapshot >= 0"),
    (
        "order_item",
        "chk_oi_free_line_zero_price",
        "line_type = 'NORMAL' OR (unit_price = 0 AND total_price = 0)",
    ),
    (
        "inventory_log",
        "chk_inv_log_qty",
        "before_qty >= 0 AND after_qty >= 0 "
        "AND ABS(after_qty - (before_qty + change_qty)) < 0.00005",
    ),
    (
        "delivery_note",
        "chk_dn_type_wh",
        "delivery_type IN ('SELF', 'DROP_SHIP') "
        "AND (delivery_type != 'DROP_SHIP' OR warehouse_id = 0) "
        "AND (delivery_type != 'SELF' OR warehouse_id > 0)",
    ),
    (
        "sales_return_item",
        "chk_sri_invariants",
        "return_qty > 0 AND (actual_qty IS NULL OR actual_qty >= 0) "
        "AND return_type IN (1, 2) AND quality_status IN (1, 2, 3, 4) "
        "AND (return_type != 2 OR actual_qty IS NULL OR actual_qty = 0)",
    ),
    (
        "sales_return_disposition",
        "chk_srd_invariants",
        "order_qty > 0 AND stock_qty >= 0 AND quality_status IN (1, 2, 3, 4)",
    ),
    ("order_payment", "chk_pay_amount_pos", "pay_amount > 0"),
    ("refund", "chk_refund_amount_pos", "refund_amount > 0"),
    (
        "monthly_statement",
        "chk_ms_amounts_nonneg",
        "total_amount >= 0 AND refund_amount >= 0 AND receivable_amount >= 0 "
        "AND paid_amount >= 0 AND unpaid_amount >= 0",
    ),
]


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    insp = sa.inspect(bind)
    for table_name, check_name, expr in _CHECKS:
        if not insp.has_table(table_name):
            continue
        existing = {c["name"] for c in insp.get_check_constraints(table_name)}
        if check_name in existing:
            continue
        if dialect == "sqlite":
            with op.batch_alter_table(table_name) as batch_op:
                batch_op.create_check_constraint(check_name, expr)
        else:
            op.create_check_constraint(check_name, table_name, expr)


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    insp = sa.inspect(bind)
    for table_name, check_name, _expr in reversed(_CHECKS):
        if not insp.has_table(table_name):
            continue
        existing = {c["name"] for c in insp.get_check_constraints(table_name)}
        if check_name not in existing:
            continue
        if dialect == "sqlite":
            with op.batch_alter_table(table_name) as batch_op:
                batch_op.drop_constraint(check_name, type_="check")
        else:
            op.drop_constraint(check_name, table_name, type_="check")
