"""Offline-generate the full MySQL 8 DDL from the current SQLAlchemy ORM metadata.

用途：
    单租户改造后，以 ORM 为唯一事实源重新生成 ``sql/00_schema_xing_chen_bio.sql``，
    避免全量初始化脚本、Alembic 迁移与模型三者漂移。本脚本不连接任何数据库，
    只使用 MySQL 方言把 ``Base.metadata`` 编译为 DDL。

用法：
    python scripts/dump_mysql_schema.py                 # 打印到 stdout
    python scripts/dump_mysql_schema.py -o sql/00_schema_xing_chen_bio.sql

约定（与 app/models/base.py 保持一致）：
    - 主键 BIGINT UNSIGNED AUTO_INCREMENT；
    - 软删列 deleted_at NOT NULL DEFAULT '1970-01-01 00:00:00'；
    - 时间列由模型 server_default 生成 CURRENT_TIMESTAMP；
    - 不使用物理外键（逻辑外键 + 应用层保证）。
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 仅导入模型以注册 metadata，不调用 create_app()，因此不会连接数据库。
import app.models  # noqa: F401,E402
from app.extensions import db  # noqa: E402
from sqlalchemy.dialects import mysql  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

DB_NAME = "xing_chen_bio"
CHARSET = "utf8mb4"
COLLATION = "utf8mb4_0900_ai_ci"


def _header(table_count: int) -> str:
    return f"""-- =============================================================================
-- 星尘生物（XingChen Bio）完整数据库建表脚本（MySQL 8.0 / 8.4 / 9.x）
-- 单租户结构（无 company_id 层），共 {table_count} 张表。
--
-- 本文件由 scripts/dump_mysql_schema.py 依据 app/models 当前 ORM 自动生成，
-- 请勿手工修改；表/字段含义以模型定义与 docstring 为准。
-- 生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
--
-- 软删除约定：deleted_at NOT NULL DEFAULT '1970-01-01 00:00:00'
-- （deleted_at = 哨兵时间表示未删除）。
-- 全新部署：MySQL 数据卷为空时，本文件由容器自动执行；或手工导入。
-- =============================================================================

CREATE DATABASE IF NOT EXISTS `{DB_NAME}`
  DEFAULT CHARACTER SET {CHARSET}
  DEFAULT COLLATE {COLLATION};

USE `{DB_NAME}`;

SET NAMES {CHARSET};
SET FOREIGN_KEY_CHECKS = 0;
"""


def _normalize_defaults(ddl: str) -> str:
    # SQLAlchemy 2.x 会把 func.now() 编译为 DEFAULT (now())；统一为兼容性最好的
    # CURRENT_TIMESTAMP，同时兼容旧版的 DEFAULT now()。
    ddl = re.sub(
        r"DEFAULT\s*\(\s*now\s*\(\s*\)\s*\)",
        "DEFAULT CURRENT_TIMESTAMP",
        ddl,
        flags=re.IGNORECASE,
    )
    ddl = re.sub(
        r"DEFAULT\s+now\s*\(\s*\)",
        "DEFAULT CURRENT_TIMESTAMP",
        ddl,
        flags=re.IGNORECASE,
    )
    return ddl


def _ensure_table_options(ddl: str) -> str:
    # 模型未显式声明 mysql_charset/mysql_engine 时，编译产物可能没有 ENGINE 子句；
    # 统一补齐引擎、字符集与排序规则（若已存在 ENGINE 则在其后追加字符集）。
    if re.search(r"ENGINE\s*=", ddl, flags=re.IGNORECASE):
        return re.sub(
            r"(ENGINE\s*=\s*[A-Za-z0-9_]+)",
            rf"\1 DEFAULT CHARSET={CHARSET} COLLATE={COLLATION}",
            ddl,
            count=1,
            flags=re.IGNORECASE,
        )
    return f"{ddl.rstrip()} ENGINE=InnoDB DEFAULT CHARSET={CHARSET} COLLATE={COLLATION}"


def _render_indexes(table, table_ddl: str) -> list[str]:
    """Render secondary indexes.

    SQLAlchemy 2.x 不一定把普通 Index 内联进 CREATE TABLE，统一补 CREATE INDEX；
    已由 CREATE TABLE 内联的唯一约束/索引（按索引名出现）跳过，避免重复创建。
    """
    statements: list[str] = []
    for index in sorted(table.indexes, key=lambda idx: idx.name or ""):
        if index.name and f"`{index.name}`" in table_ddl:
            continue
        compiled = str(CreateIndex(index).compile(dialect=mysql.dialect())).strip()
        statements.append(compiled + ";")
    return statements


def _render_table(table) -> list[str]:
    ddl = str(CreateTable(table).compile(dialect=mysql.dialect())).strip()
    ddl = _normalize_defaults(ddl)
    ddl = _ensure_table_options(ddl)

    statements = [ddl + ";"]
    statements.extend(_render_indexes(table, ddl))
    return statements


def render_schema() -> tuple[str, list[str]]:
    tables = db.metadata.sorted_tables
    names = [t.name for t in tables]

    chunks = [_header(len(tables))]
    for table in tables:
        chunks.append(f"DROP TABLE IF EXISTS `{table.name}`;")
        chunks.extend(_render_table(table))
        chunks.append("")  # 空行分隔

    chunks.append("SET FOREIGN_KEY_CHECKS = 1;")
    chunks.append("")
    return "\n".join(chunks), names


def main() -> int:
    parser = argparse.ArgumentParser(description="Dump MySQL DDL from ORM metadata.")
    parser.add_argument("-o", "--output", help="输出文件路径；缺省打印到 stdout")
    args = parser.parse_args()

    sql, names = render_schema()

    if args.output:
        out_path = Path(args.output)
        if not out_path.is_absolute():
            out_path = (Path.cwd() / out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(sql, encoding="utf-8")
        print(f"已生成 {out_path}，共 {len(names)} 张表：")
        print("  " + ", ".join(names))
    else:
        sys.stdout.write(sql)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
