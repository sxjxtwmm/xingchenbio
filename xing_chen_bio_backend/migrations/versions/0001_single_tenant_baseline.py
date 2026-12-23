"""single-tenant baseline

Revision ID: 0001_single_tenant
Revises:
Create Date: 2026-12-22

说明：
- 项目未正式上线，本迁移重置多租户时期的 0001/0002 历史（旧文件见
  migrations/archive_multitenant/）。
- 全新部署的权威结构是 sql/00_schema_xing_chen_bio.sql（与当前 ORM 对齐，
  可用 `python scripts/dump_mysql_schema.py -o sql/00_schema_xing_chen_bio.sql`
  重新生成），Docker MySQL 数据卷为空时会自动导入，部署脚本随后 stamp head。
- 若直接对空库执行 `flask db upgrade`（例如测试或临时库），本基线使用
  ORM metadata.create_all 建立全部表，保证两条初始化路径都可用。
- 后续表结构变更请正常新增 Alembic 增量迁移，不要修改本基线。
"""

from __future__ import annotations

from alembic import op

revision = "0001_single_tenant"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    import app.models  # noqa: F401  确保全部模型注册到 metadata
    from app.extensions import db

    bind = op.get_bind()
    db.metadata.create_all(bind=bind)


def downgrade() -> None:
    import app.models  # noqa: F401
    from app.extensions import db

    bind = op.get_bind()
    db.metadata.drop_all(bind=bind)
