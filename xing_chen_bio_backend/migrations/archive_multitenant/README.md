# 归档：多租户时期迁移（0001 / 0002）

这两个迁移属于 `company_id` 多租户结构，与 2026-12 后的**单租户 ORM 不兼容**：

- `0001_initial_schema` 建立的表仍含 `company_id NOT NULL` 与 `(company_id, 业务号)` 复合索引；
- `0002_idempotency_and_indexes` 仍按 `company_id` 做流水号查重和唯一索引。

项目未正式上线、无生产历史数据，因此迁移历史已重置：

- 全新库以 `sql/00_schema_xing_chen_bio.sql`（由当前 ORM 生成）为准；
- `versions/0001_single_tenant_baseline.py` 为新的唯一基线；
- 部署脚本首次初始化时执行 `flask db stamp head`。

如未来需要从旧多租户库升级，不要直接重放这两个迁移后接新基线；请先备份，并使用
`scripts/migrate_single_tenant.py --apply` 完成删列与索引收敛，再按当时结构补增量迁移。
