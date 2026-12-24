"""SQL 查询辅助工具。"""

from __future__ import annotations


def escape_like(keyword: str | None) -> str:
    """把用户输入转义为安全的 LIKE 包含匹配模式（需配合 ``ilike(pattern, escape="\\\\")``）。

    不转义时用户输入 ``%`` / ``_`` 会被数据库当作通配符，轻则搜索失真，
    重则让单条件匹配全表。反斜杠、百分号、下划线均按字面量匹配。
    """
    text = (keyword or "").replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{text}%"