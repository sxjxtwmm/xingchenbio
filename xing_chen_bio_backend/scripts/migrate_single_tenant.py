"""Migrate a single MySQL database from multi-tenant company_id to single-tenant schema.

Default is dry-run. It only reads and prints the planned DDL. To execute:

    python scripts/migrate_single_tenant.py --apply

Safety:
1. Back up the database first.
2. The script refuses to merge multiple real tenant IDs automatically.
3. It checks composite unique indexes for collisions after company_id is removed.
4. sys_dict.company_id=0 global dictionary rows are normalized to the retained tenant.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
from sqlalchemy import inspect, text

load_dotenv(PROJECT_ROOT / ".env")

from app import create_app
from app.extensions import db


def _quote(identifier: str) -> str:
    return f"`{identifier.replace('`', '``')}`"


def _tables_with_company_id(inspector) -> list[str]:
    result = []
    for table_name in inspector.get_table_names():
        columns = {col["name"] for col in inspector.get_columns(table_name)}
        if "company_id" in columns:
            result.append(table_name)
    return sorted(result)


def _tenant_ids(bind, table_name: str) -> set[int]:
    rows = bind.execute(
        text(f"SELECT DISTINCT company_id FROM {_quote(table_name)}")
    ).fetchall()
    return {int(row[0]) for row in rows if row[0] is not None}


def _mysql_granted_privileges(session, database_name: str) -> set[str]:
    """Return privileges granted at global or current-database level."""
    rows = session.execute(text("SHOW GRANTS FOR CURRENT_USER")).scalars().all()
    privileges: set[str] = set()
    db_upper = database_name.upper()

    for grant_sql in rows:
        match = re.search(
            r"\bON\s+(`[^`]+`|\*)\s*\.\s*(?:`[^`]+`|\*)",
            grant_sql,
            flags=re.IGNORECASE,
        )
        if not match:
            continue

        schema = match.group(1).replace("`", "").upper()
        if schema not in {"*", db_upper}:
            continue

        privilege_clause = grant_sql[: match.start()].upper()
        if "ALL PRIVILEGES" in privilege_clause:
            privileges.update({"SELECT", "UPDATE", "ALTER", "DROP", "INDEX", "CREATE"})
        else:
            for privilege in ("SELECT", "UPDATE", "ALTER", "DROP", "INDEX", "CREATE"):
                if re.search(rf"\b{privilege}\b", privilege_clause):
                    privileges.add(privilege)

    return privileges


def _check_unique_collisions(bind, inspector, table_name: str) -> list[str]:
    """Return duplicate groups for unique indexes that contain company_id."""
    problems: list[str] = []
    indexes = inspector.get_indexes(table_name)
    for index in indexes:
        if not index.get("unique"):
            continue
        columns = index.get("column_names") or []
        if "company_id" not in columns:
            continue
        other_columns = [c for c in columns if c != "company_id"]
        if not other_columns:
            continue

        quoted_cols = ", ".join(_quote(c) for c in other_columns)
        sql = f"""
            SELECT {quoted_cols}, COUNT(*) AS cnt
            FROM {_quote(table_name)}
            GROUP BY {quoted_cols}
            HAVING COUNT(*) > 1
            LIMIT 5
        """
        duplicates = bind.execute(text(sql)).fetchall()
        if duplicates:
            idx_name = index.get("name", "unknown")
            problems.append(
                f"{table_name}.{idx_name} 去掉 company_id 后存在 {len(duplicates)} 组重复键，"
                f"字段: {other_columns}"
            )
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Convert xingchenbio database to single tenant.")
    parser.add_argument("--apply", action="store_true", help="Actually execute DDL. Default is dry-run.")
    parser.add_argument(
        "--target-company-id",
        type=int,
        default=1,
        help="Retained local tenant ID. Global sys_dict rows with company_id=0 are mapped to it.",
    )
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        bind = db.engine
        if bind.dialect.name != "mysql":
            print(f"当前数据库类型为 {bind.dialect.name}；本脚本面向 MySQL，已停止。", file=sys.stderr)
            return 2

        inspector = inspect(bind)
        tables = _tables_with_company_id(inspector)
        if not tables:
            print("未发现含 company_id 的业务表，数据库可能已经完成迁移。")
            if inspector.has_table("company"):
                print("但仍存在 company 表；确认无数据依赖后可手动 DROP TABLE `company`。")
            return 0

        session = db.session
        all_tenant_ids: dict[str, set[int]] = {}
        for table in tables:
            ids = _tenant_ids(session, table)
            if ids:
                all_tenant_ids[table] = ids

        distinct_ids = set().union(*all_tenant_ids.values()) if all_tenant_ids else set()
        removable_ids = {0, args.target_company_id}
        unexpected_ids = distinct_ids - removable_ids
        if unexpected_ids:
            print("检测到多个真实租户 ID，不能自动合并：", file=sys.stderr)
            for table, ids in sorted(all_tenant_ids.items()):
                real = sorted(i for i in ids if i not in removable_ids)
                if real:
                    print(f"  {table}: {real}", file=sys.stderr)
            print(
                "请先按客户/单据/库存等业务主键制定租户映射和唯一键冲突处理方案，再执行迁移。",
                file=sys.stderr,
            )
            return 3

        collision_problems: list[str] = []
        for table in tables:
            collision_problems.extend(_check_unique_collisions(session, inspector, table))
        if collision_problems:
            print("唯一索引冲突检查未通过：", file=sys.stderr)
            for item in collision_problems:
                print(f"  - {item}", file=sys.stderr)
            return 4

        required_privileges = {"SELECT", "ALTER"}
        if "sys_dict" in tables:
            required_privileges.add("UPDATE")
        if inspector.has_table("company"):
            required_privileges.add("DROP")

        granted_privileges = _mysql_granted_privileges(session, bind.url.database or "")
        missing_privileges = required_privileges - granted_privileges
        if missing_privileges:
            current_user = session.execute(text("SELECT CURRENT_USER()")).scalar()
            print("当前数据库账号缺少迁移所需权限：", file=sys.stderr)
            print(f"  账号：{current_user}", file=sys.stderr)
            print(f"  缺少：{', '.join(sorted(missing_privileges))}", file=sys.stderr)
            print(
                "请使用高权限账号执行迁移，或由 DBA 授权后重试。脚本不会在权限不足时执行写入。",
                file=sys.stderr,
            )
            if args.apply:
                return 5

        print("迁移计划：")
        if "sys_dict" in tables:
            print(
                f"  UPDATE `sys_dict` SET `company_id`={args.target_company_id} "
                "WHERE `company_id`=0;"
            )
        for table in tables:
            print(f"  ALTER TABLE {_quote(table)} DROP COLUMN `company_id`;")
        if inspector.has_table("company"):
            print("  DROP TABLE `company`;")

        if not args.apply:
            print("\nDry-run 未修改数据库。确认已备份后追加 --apply 执行。")
            return 0

        print("\n开始执行迁移 ...")
        if "sys_dict" in tables:
            session.execute(
                text(
                    "UPDATE `sys_dict` SET `company_id` = :target "
                    "WHERE `company_id` = 0"
                ),
                {"target": args.target_company_id},
            )
            db.session.commit()

        for table in tables:
            session.execute(text(f"ALTER TABLE {_quote(table)} DROP COLUMN `company_id`"))
            print(f"  已删除 {table}.company_id")

        if inspector.has_table("company"):
            session.execute(text("DROP TABLE `company`"))
            print("  已删除 company 表")

        print("单租户数据库迁移完成。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
