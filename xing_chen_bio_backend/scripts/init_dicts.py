"""Flask CLI command: seed built-in system dictionaries."""

from __future__ import annotations

import click
from flask import Flask
from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO
from app.extensions import db
from app.models.org import SysDict

DEFAULT_SYSTEM_DICTS: list[tuple[str, str, str, int]] = [
    ("customer_level", "NORMAL", "普通客户", 1),
    ("customer_level", "VIP", "VIP客户", 2),
    ("customer_level", "SVIP", "SVIP核心客户", 3),
    ("delivery_type", "SELF", "自仓发货", 1),
    ("delivery_type", "DROP_SHIP", "供应商代发", 2),
    ("platform", "1688", "阿里巴巴1688", 1),
    ("platform", "TMALL", "天猫", 2),
    ("platform", "DOUYIN", "抖音小店", 3),
    ("platform", "OFFLINE", "线下大客户", 4),
    ("base_unit", "kg", "千克 (kg)", 1),
    ("base_unit", "g", "克 (g)", 2),
    ("base_unit", "L", "升 (L)", 3),
    ("base_unit", "mL", "毫升 (mL)", 4),
    ("aux_unit", "桶", "桶", 1),
    ("aux_unit", "袋", "袋", 2),
    ("aux_unit", "瓶", "瓶", 3),
]


def seed_global_dicts() -> int:
    """Idempotently insert default system dictionaries."""
    inserted = 0
    for dict_type, dict_code, dict_label, sort in DEFAULT_SYSTEM_DICTS:
        exists = db.session.scalars(
            select(SysDict).where(
                SysDict.dict_type == dict_type,
                SysDict.dict_code == dict_code,
                SysDict.deleted_at == DELETED_AT_ZERO,
            )
        ).first()
        if exists is None:
            db.session.add(
                SysDict(
                    dict_type=dict_type,
                    dict_code=dict_code,
                    dict_label=dict_label,
                    sort=sort,
                    status=1,
                )
            )
            inserted += 1
    db.session.commit()
    return inserted


def register_init_dicts_cli(app: Flask) -> None:
    @app.cli.command("init-dicts")
    def init_dicts_command() -> None:
        """Initialize built-in system dictionaries."""
        count = seed_global_dicts()
        click.echo(f"Initialized sys_dict rows: {count} inserted.")
