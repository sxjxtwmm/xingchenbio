"""purchase return-to-supplier orders and supplier claim ledger

Revision ID: 0006_purchase_return_claim
Revises: 0005_return_disposition
Create Date: 2026-12-23

背景（2026-12-23 老板确认）：
发给客户后发现质量问题、退回并判定为供应商责任的货，需要退给供应商并跟踪
审批/出库/签收；同时建立供应商索赔台账，支持货款抵扣/现金赔偿与分次核销。

新增表：
- purchase_return_order / purchase_return_item：退供单与明细（成本快照、指定批次）；
- supplier_claim：索赔/扣款单（OPEN/PARTIAL/SETTLED/CANCELLED）；
- supplier_claim_settlement：分次核销流水（只增）。

新增权限并对存量预设角色补授权（seed_preset_roles 对已存在角色只跳过不对账）：
- purchaser: purchase:return, claim:read, claim:manage
- warehouse: purchase:return
- finance:   purchase:return_approve, claim:read, claim:manage, claim:settle
管理员（超管/显式授权自定义角色）天然拥有全部权限。

全新库由 sql/00_schema_xing_chen_bio.sql 直接包含这些表；
本迁移仅用于已存在的单租户开发/生产库增量升级。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_purchase_return_claim"
down_revision = "0005_return_disposition"
branch_labels = None
depends_on = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer, "sqlite")
_DT = sa.DateTime()


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", _DT, nullable=True, server_default=sa.func.now()),
        sa.Column("updated_at", _DT, nullable=True, server_default=sa.func.now()),
        sa.Column(
            "deleted_at",
            _DT,
            nullable=False,
            server_default=sa.text("'1970-01-01 00:00:00'"),
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "purchase_return_order",
        sa.Column("id", _BIGINT, autoincrement=True, nullable=False),
        sa.Column("return_no", sa.String(length=32), nullable=False),
        sa.Column("supplier_id", _BIGINT, nullable=False),
        sa.Column("warehouse_id", _BIGINT, nullable=False, server_default="0"),
        sa.Column("purchase_order_id", _BIGINT, nullable=True),
        sa.Column(
            "status", sa.String(length=20), nullable=False,
            server_default="PENDING_APPROVAL",
        ),
        sa.Column("return_reason", sa.String(length=500), nullable=True, server_default=""),
        sa.Column("logistics_company", sa.String(length=64), nullable=True, server_default=""),
        sa.Column("tracking_no", sa.String(length=64), nullable=True, server_default=""),
        sa.Column("receive_remark", sa.String(length=255), nullable=True, server_default=""),
        sa.Column("status_remark", sa.String(length=255), nullable=True, server_default=""),
        sa.Column("total_qty", sa.Numeric(14, 4), nullable=False, server_default="0.0000"),
        sa.Column("total_cost_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("approver_id", _BIGINT, nullable=True),
        sa.Column("approved_at", _DT, nullable=True),
        sa.Column("shipper_id", _BIGINT, nullable=True),
        sa.Column("shipped_at", _DT, nullable=True),
        sa.Column("receiver_id", _BIGINT, nullable=True),
        sa.Column("received_at", _DT, nullable=True),
        sa.Column("closed_at", _DT, nullable=True),
        sa.Column("cancelled_at", _DT, nullable=True),
        sa.Column("remark", sa.String(length=500), nullable=True, server_default=""),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("return_no", "deleted_at", name="uk_pro_return_no"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        comment="退供应商单主表",
    )
    op.create_index("idx_pro_supplier", "purchase_return_order", ["supplier_id"])
    op.create_index("idx_pro_po", "purchase_return_order", ["purchase_order_id"])
    op.create_index(
        "idx_pro_status_ctime", "purchase_return_order", ["status", "created_at"]
    )

    op.create_table(
        "purchase_return_item",
        sa.Column("id", _BIGINT, autoincrement=True, nullable=False),
        sa.Column("return_id", _BIGINT, nullable=False),
        sa.Column("purchase_item_id", _BIGINT, nullable=True),
        sa.Column("sku_id", _BIGINT, nullable=False),
        sa.Column("batch_id", _BIGINT, nullable=False),
        sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
        sa.Column("stock_qty", sa.Numeric(14, 4), nullable=False),
        sa.Column("unit", sa.String(length=20), nullable=True, server_default=""),
        sa.Column("unit_cost", sa.Numeric(14, 4), nullable=False, server_default="0.0000"),
        sa.Column("cost_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("reason", sa.String(length=255), nullable=True, server_default=""),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        comment="退供应商单明细",
    )
    op.create_index("idx_pri_return", "purchase_return_item", ["return_id"])
    op.create_index("idx_pri_sku", "purchase_return_item", ["sku_id"])
    op.create_index("idx_pri_batch", "purchase_return_item", ["batch_id"])

    op.create_table(
        "supplier_claim",
        sa.Column("id", _BIGINT, autoincrement=True, nullable=False),
        sa.Column("claim_no", sa.String(length=32), nullable=False),
        sa.Column("supplier_id", _BIGINT, nullable=False),
        sa.Column("purchase_return_id", _BIGINT, nullable=True),
        sa.Column("purchase_order_id", _BIGINT, nullable=True),
        sa.Column("claim_type", sa.String(length=16), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("settled_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="OPEN"),
        sa.Column("reason", sa.String(length=500), nullable=True, server_default=""),
        sa.Column("remark", sa.String(length=500), nullable=True, server_default=""),
        sa.Column("operator_id", _BIGINT, nullable=True),
        sa.Column("settled_at", _DT, nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("claim_no", "deleted_at", name="uk_sc_claim_no"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        comment="供应商索赔扣款台账",
    )
    op.create_index("idx_sc_supplier_status", "supplier_claim", ["supplier_id", "status"])
    op.create_index("idx_sc_return", "supplier_claim", ["purchase_return_id"])
    op.create_index("idx_sc_po", "supplier_claim", ["purchase_order_id"])

    op.create_table(
        "supplier_claim_settlement",
        sa.Column("id", _BIGINT, autoincrement=True, nullable=False),
        sa.Column("claim_id", _BIGINT, nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("ref_no", sa.String(length=64), nullable=True, server_default=""),
        sa.Column("remark", sa.String(length=255), nullable=True, server_default=""),
        sa.Column("operator_id", _BIGINT, nullable=True),
        sa.Column("created_at", _DT, nullable=True, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_0900_ai_ci",
        comment="供应商索赔核销流水",
    )
    op.create_index("idx_scs_claim", "supplier_claim_settlement", ["claim_id"])

    # 1) 权限目录（与 app/core/permissions.py 对齐），幂等插入。
    op.execute(
        """
        INSERT IGNORE INTO auth_permission
            (perm_code, perm_name, resource, action)
        VALUES
            ('purchase:return', '退供应商单新建/出库/签收登记', 'purchase', 'return'),
            ('purchase:return_approve', '退供应商单审批/驳回/结案', 'purchase', 'return_approve'),
            ('claim:read', '供应商索赔扣款台账查看', 'claim', 'read'),
            ('claim:manage', '供应商索赔登记与作废', 'claim', 'manage'),
            ('claim:settle', '供应商索赔核销/货款扣款确认', 'claim', 'settle')
        """
    )

    # 2) 存量预设角色补授权（INSERT IGNORE 依赖 uk_auth_role_perm 去重）。
    role_perms = {
        "purchaser": ["purchase:return", "claim:read", "claim:manage"],
        "warehouse": ["purchase:return"],
        "finance": [
            "purchase:return_approve",
            "claim:read",
            "claim:manage",
            "claim:settle",
        ],
    }
    for role_code, codes in role_perms.items():
        in_codes = ", ".join(f"'{c}'" for c in codes)
        op.execute(
            f"""
            INSERT IGNORE INTO auth_role_permission (role_id, permission_id)
            SELECT r.id, p.id
            FROM auth_role r
            INNER JOIN auth_permission p
                ON p.perm_code IN ({in_codes})
            WHERE r.role_code = '{role_code}'
              AND r.deleted_at = '1970-01-01 00:00:00'
            """
        )


def downgrade() -> None:
    op.drop_index("idx_scs_claim", table_name="supplier_claim_settlement")
    op.drop_table("supplier_claim_settlement")

    op.drop_index("idx_sc_po", table_name="supplier_claim")
    op.drop_index("idx_sc_return", table_name="supplier_claim")
    op.drop_index("idx_sc_supplier_status", table_name="supplier_claim")
    op.drop_table("supplier_claim")

    op.drop_index("idx_pri_batch", table_name="purchase_return_item")
    op.drop_index("idx_pri_sku", table_name="purchase_return_item")
    op.drop_index("idx_pri_return", table_name="purchase_return_item")
    op.drop_table("purchase_return_item")

    op.drop_index("idx_pro_status_ctime", table_name="purchase_return_order")
    op.drop_index("idx_pro_po", table_name="purchase_return_order")
    op.drop_index("idx_pro_supplier", table_name="purchase_return_order")
    op.drop_table("purchase_return_order")

    op.execute(
        """
        DELETE rp FROM auth_role_permission rp
        INNER JOIN auth_permission p ON p.id = rp.permission_id
        WHERE p.perm_code IN (
            'purchase:return', 'purchase:return_approve',
            'claim:read', 'claim:manage', 'claim:settle'
        )
        """
    )
    op.execute(
        """
        DELETE FROM auth_permission
        WHERE perm_code IN (
            'purchase:return', 'purchase:return_approve',
            'claim:read', 'claim:manage', 'claim:settle'
        )
        """
    )
