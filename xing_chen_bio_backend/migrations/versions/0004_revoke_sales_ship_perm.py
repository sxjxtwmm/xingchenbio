"""revoke fulfillment:ship from shop_manager / sales_manager

Revision ID: 0004_revoke_sales_ship
Revises: 0003_order_item_line_type
Create Date: 2026-12-23

背景（2026-12-23 老板拍板）：
订单发货/签收（含供应商代发安排）仅由仓管(warehouse)与管理员负责；
店长(shop_manager)、销售经理(sales_manager)不再拥有 fulfillment:ship。

seed_preset_roles 对已存在角色只跳过、不做权限对账，因此改模板不会自动
回收开发/生产库中已经写入的角色权限行，需要本迁移显式删除。

说明：
- 仅回收两个销售线管理预设角色的 fulfillment:ship；
- 仓管、超管及管理员自定义角色的授权不受影响；
- 权限由 AuthService._build_claims 每请求实时查库，删除后立即生效，
  无需递增 token_version、无需强制重新登录。
- downgrade 不自动恢复该授权（权限回收属一次性安全收口）；如确需回退，
  由管理员在角色管理中重新勾选，或手工插入 auth_role_permission。
"""

from __future__ import annotations

from alembic import op

revision = "0004_revoke_sales_ship"
down_revision = "0003_order_item_line_type"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM auth_role_permission
        WHERE role_id IN (
            SELECT id FROM auth_role
            WHERE role_code IN ('shop_manager', 'sales_manager')
        )
          AND permission_id IN (
            SELECT id FROM auth_permission
            WHERE perm_code = 'fulfillment:ship'
        )
        """
    )


def downgrade() -> None:
    # 不自动恢复已回收的发货权限，详见模块 docstring。
    pass
