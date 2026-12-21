"""Add idempotency_record table and unique third-party payment/refund indexes.

Revision ID: 0002_idempotency_and_indexes
Revises: 0001_initial_schema
Create Date: 2026-12-21 14:05:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# revision identifiers, used by Alembic.
revision = "0002_idempotency_and_indexes"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def _index_names(bind, table_name: str) -> set[str]:
    inspector = sa.inspect(bind)
    if not inspector.has_table(table_name):
        return set()
    return {idx["name"] for idx in inspector.get_indexes(table_name)}


def _normalize_empty_third_party_no(table_name: str) -> None:
    op.execute(
        sa.text(
            f"UPDATE {table_name} "
            "SET third_party_no = NULL "
            "WHERE third_party_no IS NOT NULL AND TRIM(third_party_no) = ''"
        )
    )


def _assert_no_duplicate_third_party_no(bind, table_name: str) -> None:
    duplicate_rows = bind.execute(
        sa.text(
            f"""
            SELECT company_id, third_party_no, COUNT(*) AS cnt
            FROM {table_name}
            WHERE third_party_no IS NOT NULL
            GROUP BY company_id, third_party_no
            HAVING COUNT(*) > 1
            ORDER BY cnt DESC
            LIMIT 20
            """
        )
    ).fetchall()
    if duplicate_rows:
        details = "; ".join(
            f"company_id={row[0]}, third_party_no={row[1]}, count={row[2]}"
            for row in duplicate_rows
        )
        raise RuntimeError(
            f"{table_name} 存在重复第三方流水号，无法创建唯一约束：{details}。"
            "请先核对并合并/修正重复流水后再执行迁移。"
        )


def _replace_third_party_index(
    table_name: str,
    old_index_name: str,
    unique_index_name: str,
    *,
    alter_nullable: bool = False,
) -> None:
    bind = op.get_bind()
    # 先放开可空，否则把 '' 归一为 NULL 会被 NOT NULL 约束拒绝
    if alter_nullable:
        with op.batch_alter_table(table_name, schema=None) as batch_op:
            batch_op.alter_column(
                "third_party_no",
                existing_type=sa.String(length=64),
                nullable=True,
            )
    _normalize_empty_third_party_no(table_name)
    _assert_no_duplicate_third_party_no(bind, table_name)

    names = _index_names(bind, table_name)
    with op.batch_alter_table(table_name, schema=None) as batch_op:
        if unique_index_name in names:
            batch_op.drop_index(unique_index_name)
        if old_index_name in names and old_index_name != unique_index_name:
            batch_op.drop_index(old_index_name)
        batch_op.create_index(
            unique_index_name,
            ["company_id", "third_party_no"],
            unique=True,
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("idempotency_record"):
        op.create_table(
            "idempotency_record",
            sa.Column("biz_type", sa.String(length=32), nullable=False),
            sa.Column("idempotency_key", sa.String(length=64), nullable=False),
            sa.Column("biz_id", sa.String(length=64), nullable=True),
            sa.Column("response_json", sa.Text(), nullable=True),
            sa.Column(
                "id",
                sa.BigInteger()
                .with_variant(mysql.BIGINT(unsigned=True), "mysql")
                .with_variant(sa.Integer(), "sqlite"),
                autoincrement=True,
                nullable=False,
            ),
            sa.Column(
                "company_id",
                sa.BigInteger().with_variant(mysql.BIGINT(unsigned=True), "mysql"),
                nullable=False,
            ),
            sa.Column(
                "created_at",
                sa.DateTime(),
                server_default=sa.text("CURRENT_TIMESTAMP"),
                nullable=True,
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "company_id",
                "biz_type",
                "idempotency_key",
                name="uk_idem_company_biz_key",
            ),
        )
        with op.batch_alter_table("idempotency_record", schema=None) as batch_op:
            batch_op.create_index(
                batch_op.f("ix_idempotency_record_company_id"),
                ["company_id"],
                unique=False,
            )

    if inspector.has_table("order_payment"):
        _replace_third_party_index(
            "order_payment",
            "idx_pay_company_third",
            "uk_pay_company_third",
        )

    if inspector.has_table("refund"):
        _replace_third_party_index(
            "refund",
            "idx_refund_company_third",
            "uk_refund_company_third",
            alter_nullable=True,
        )


def downgrade() -> None:
    bind = op.get_bind()

    if sa.inspect(bind).has_table("refund"):
        names = _index_names(bind, "refund")
        with op.batch_alter_table("refund", schema=None) as batch_op:
            if "uk_refund_company_third" in names:
                batch_op.drop_index("uk_refund_company_third")
            if "idx_refund_company_third" not in names:
                batch_op.create_index(
                    "idx_refund_company_third",
                    ["company_id", "third_party_no"],
                    unique=False,
                )

    if sa.inspect(bind).has_table("order_payment"):
        names = _index_names(bind, "order_payment")
        with op.batch_alter_table("order_payment", schema=None) as batch_op:
            if "uk_pay_company_third" in names:
                batch_op.drop_index("uk_pay_company_third")
            if "idx_pay_company_third" not in names:
                batch_op.create_index(
                    "idx_pay_company_third",
                    ["company_id", "third_party_no"],
                    unique=False,
                )

    if sa.inspect(bind).has_table("idempotency_record"):
        op.drop_table("idempotency_record")
