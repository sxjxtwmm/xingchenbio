"""finance:approve permission catalog seed

Revision ID: 0010_finance_approve_perm
Revises: 0009_refund_approval
Create Date: 2026-12-23

0009 增加了大额退款/应收调整审批状态机，但未把审批权限码 finance:approve
写入存量库的 auth_permission 目录，导致角色管理界面无法勾选、显式授权。

本迁移仅幂等补齐「权限目录」一行，不向任何预设角色自动授予：
按老板确认的口径，退款/应收审批权只属于超管或被显式授权的自定义管理角色，
finance 预设角色默认没有 finance:approve。

全新库由应用启动时 ensure_builtin_permissions 从 PERMISSION_CATALOG 同步，
本迁移用于已存在的 MySQL/SQLite 增量库，且不使用 MySQL 专属 INSERT IGNORE，
通过先查后插兼容两种方言。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010_finance_approve_perm"
down_revision = "0009_refund_approval"
branch_labels = None
depends_on = None

_PERM_CODE = "finance:approve"
_PERM_NAME = "大额退款/应收调整审批通过或驳回（管理员复核）"
_RESOURCE = "finance"
_ACTION = "approve"


def upgrade() -> None:
    bind = op.get_bind()
    exists = bind.execute(
        sa.text("SELECT 1 FROM auth_permission WHERE perm_code = :code LIMIT 1"),
        {"code": _PERM_CODE},
    ).first()
    if exists is None:
        bind.execute(
            sa.text(
                """
                INSERT INTO auth_permission (perm_code, perm_name, resource, action)
                VALUES (:code, :name, :resource, :action)
                """
            ),
            {
                "code": _PERM_CODE,
                "name": _PERM_NAME,
                "resource": _RESOURCE,
                "action": _ACTION,
            },
        )


def downgrade() -> None:
    # 有意保留权限目录行：该权限可能已被显式授予自定义角色，直接删除会因
    # auth_role_permission 外键或管理员配置丢失而失败/误删授权。回滚列结构
    # （0009 downgrade）时无需连带清理目录。
    return None
