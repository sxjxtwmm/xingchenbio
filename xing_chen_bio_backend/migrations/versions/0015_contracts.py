"""add unified sales and purchase contract tables and order/po contract_id links

Revision ID: 0015_contracts
Revises: 0014_followup_enhancements
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0015_contracts"
down_revision = "0014_followup_enhancements"
branch_labels = None
depends_on = None

_PKINT = (
    sa.BigInteger()
    .with_variant(mysql.BIGINT(unsigned=True), "mysql")
    .with_variant(sa.Integer, "sqlite")
)
_UBIGINT = (
    sa.BigInteger()
    .with_variant(mysql.BIGINT(unsigned=True), "mysql")
    .with_variant(sa.Integer, "sqlite")
)
_UTINYINT = sa.SmallInteger().with_variant(mysql.TINYINT(unsigned=True), "mysql")

_CONTRACT_PERMS: tuple[tuple[str, str, str, str], ...] = (
    ("contract:write", "销售合同制作、编辑、提交、双签归档与转订单", "contract", "write"),
    ("contract:approve", "销售合同审核定稿、驳回、作废与模板维护", "contract", "approve"),
    ("contract:purchase_write", "采购合同制作、编辑、提交、双签归档与转采购单", "contract", "purchase_write"),
    ("contract:purchase_approve", "采购合同审核定稿、驳回、作废与采购模板维护", "contract", "purchase_approve"),
)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("contract_template"):
        op.create_table(
            "contract_template",
            sa.Column("id", _PKINT, primary_key=True, autoincrement=True),
            sa.Column("template_code", sa.String(64), nullable=False),
            sa.Column("template_name", sa.String(128), nullable=False),
            sa.Column("direction", sa.String(20), nullable=False),
            sa.Column("contract_type", sa.String(20), nullable=False),
            sa.Column("title_text", sa.String(255), nullable=False),
            sa.Column(
                "default_tax_mode",
                sa.String(32),
                nullable=False,
                server_default="TAX_INCLUDED_13",
            ),
            sa.Column("clauses_json", sa.Text(), nullable=False),
            sa.Column("is_default", _UTINYINT, nullable=False, server_default="0"),
            sa.Column("status", _UTINYINT, nullable=False, server_default="1"),
            sa.Column("created_by", _UBIGINT, nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column(
                "deleted_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("'1970-01-01 00:00:00'"),
            ),
            sa.UniqueConstraint("template_code", "deleted_at", name="uk_ct_tpl_code"),
            sa.CheckConstraint("direction IN ('SALES', 'PURCHASE')", name="chk_ct_tpl_direction"),
            sa.CheckConstraint(
                "contract_type IN ('SPOT', 'MONTHLY', 'FRAMEWORK')",
                name="chk_ct_tpl_type",
            ),
        )
        op.create_index(
            "idx_ct_tpl_dir_type",
            "contract_template",
            ["direction", "contract_type", "status"],
        )

    if not insp.has_table("contract"):
        op.create_table(
            "contract",
            sa.Column("id", _PKINT, primary_key=True, autoincrement=True),
            sa.Column("contract_no", sa.String(64), nullable=False),
            sa.Column("direction", sa.String(20), nullable=False),
            sa.Column("contract_type", sa.String(20), nullable=False),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("template_id", _UBIGINT, nullable=True),
            sa.Column("status", sa.String(24), nullable=False, server_default="DRAFT"),
            sa.Column("customer_id", _UBIGINT, nullable=True),
            sa.Column("supplier_id", _UBIGINT, nullable=True),
            sa.Column("contact_id", _UBIGINT, nullable=True),
            sa.Column("shop_id", _UBIGINT, nullable=True),
            sa.Column("entity_id", _UBIGINT, nullable=True),
            sa.Column("employee_id", _UBIGINT, nullable=True),
            sa.Column("source_order_id", _UBIGINT, nullable=True),
            sa.Column("source_purchase_id", _UBIGINT, nullable=True),
            sa.Column("sign_date", sa.Date(), nullable=True),
            sa.Column("valid_until", sa.Date(), nullable=True),
            sa.Column("sign_place", sa.String(128), nullable=True, server_default=""),
            sa.Column(
                "tax_mode",
                sa.String(32),
                nullable=False,
                server_default="TAX_INCLUDED_13",
            ),
            sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False, server_default="13.00"),
            sa.Column(
                "settlement_type",
                sa.String(24),
                nullable=False,
                server_default="PREPAID",
            ),
            sa.Column("deposit_ratio", sa.Numeric(5, 2), nullable=True),
            sa.Column("monthly_due_day", _UTINYINT, nullable=True),
            sa.Column(
                "freight_payer",
                sa.String(20),
                nullable=False,
                server_default="SELLER",
            ),
            sa.Column("delivery_days", sa.Integer(), nullable=True, server_default="3"),
            sa.Column("delivery_address", sa.String(255), nullable=True, server_default=""),
            sa.Column("delivery_contact", sa.String(50), nullable=True, server_default=""),
            sa.Column("delivery_phone", sa.String(32), nullable=True, server_default=""),
            sa.Column("total_qty", sa.Numeric(14, 4), nullable=False, server_default="0.0000"),
            sa.Column("total_amount", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("total_amount_cn", sa.String(255), nullable=True, server_default="零元整"),
            sa.Column("party_a_snapshot_json", sa.Text(), nullable=True),
            sa.Column("party_b_snapshot_json", sa.Text(), nullable=True),
            sa.Column("clauses_json", sa.Text(), nullable=True),
            sa.Column("clauses_modified", _UTINYINT, nullable=False, server_default="0"),
            sa.Column(
                "approval_required_reasons",
                sa.String(500),
                nullable=True,
                server_default="",
            ),
            sa.Column("submitted_by", _UBIGINT, nullable=True),
            sa.Column("submitted_user_id", _UBIGINT, nullable=True),
            sa.Column("submitted_at", sa.DateTime(), nullable=True),
            sa.Column("reviewed_by", _UBIGINT, nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("review_remark", sa.String(500), nullable=True, server_default=""),
            sa.Column("sent_at", sa.DateTime(), nullable=True),
            sa.Column("signed_at", sa.DateTime(), nullable=True),
            sa.Column("signed_file_name", sa.String(255), nullable=True, server_default=""),
            sa.Column("signed_file_path", sa.String(255), nullable=True, server_default=""),
            sa.Column("signed_file_mime", sa.String(64), nullable=True, server_default=""),
            sa.Column("signed_file_size", sa.Integer(), nullable=True),
            sa.Column("void_reason", sa.String(500), nullable=True, server_default=""),
            sa.Column("voided_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("remark", sa.String(500), nullable=True, server_default=""),
            sa.Column("created_by", _UBIGINT, nullable=True),
            sa.Column("created_user_id", _UBIGINT, nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column(
                "deleted_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("'1970-01-01 00:00:00'"),
            ),
            sa.UniqueConstraint("contract_no", "deleted_at", name="uk_ct_contract_no"),
            sa.CheckConstraint("direction IN ('SALES', 'PURCHASE')", name="chk_ct_direction"),
            sa.CheckConstraint(
                "contract_type IN ('SPOT', 'MONTHLY', 'FRAMEWORK')",
                name="chk_ct_type",
            ),
            sa.CheckConstraint(
                "(direction = 'SALES' AND customer_id IS NOT NULL AND supplier_id IS NULL) "
                "OR (direction = 'PURCHASE' AND supplier_id IS NOT NULL AND customer_id IS NULL)",
                name="chk_ct_party_dir",
            ),
            sa.CheckConstraint(
                "total_qty >= 0 AND total_amount >= 0 AND tax_rate >= 0 AND tax_rate <= 100",
                name="chk_ct_amounts_nonneg",
            ),
        )
        op.create_index("idx_ct_dir_status_ctime", "contract", ["direction", "status", "created_at"])
        op.create_index("idx_ct_customer", "contract", ["customer_id"])
        op.create_index("idx_ct_supplier", "contract", ["supplier_id"])
        op.create_index("idx_ct_shop", "contract", ["shop_id"])
        op.create_index("idx_ct_employee", "contract", ["employee_id"])
        op.create_index("idx_ct_source_order", "contract", ["source_order_id"])
        op.create_index("idx_ct_source_purchase", "contract", ["source_purchase_id"])

    if not insp.has_table("contract_item"):
        op.create_table(
            "contract_item",
            sa.Column("id", _PKINT, primary_key=True, autoincrement=True),
            sa.Column("contract_id", _UBIGINT, nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("sku_id", _UBIGINT, nullable=True),
            sa.Column("product_name", sa.String(255), nullable=False),
            sa.Column("spec_text", sa.String(255), nullable=True, server_default=""),
            sa.Column("package_size", sa.String(100), nullable=True, server_default=""),
            sa.Column("unit", sa.String(20), nullable=False, server_default="kg"),
            sa.Column("quantity", sa.Numeric(14, 4), nullable=False),
            sa.Column("unit_price", sa.Numeric(14, 4), nullable=False),
            sa.Column("line_amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("quality_standard", sa.String(255), nullable=True, server_default=""),
            sa.Column("item_remark", sa.String(255), nullable=True, server_default=""),
            sa.Column("created_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=True, server_default=sa.func.now()),
            sa.Column(
                "deleted_at",
                sa.DateTime(),
                nullable=False,
                server_default=sa.text("'1970-01-01 00:00:00'"),
            ),
            sa.CheckConstraint("quantity > 0", name="chk_cti_qty_pos"),
            sa.CheckConstraint(
                "unit_price >= 0 AND line_amount >= 0",
                name="chk_cti_price_nonneg",
            ),
        )
        op.create_index("idx_cti_contract", "contract_item", ["contract_id"])
        op.create_index("idx_cti_sku", "contract_item", ["sku_id"])

    if insp.has_table("order_info"):
        ord_cols = {c["name"] for c in insp.get_columns("order_info")}
        if "contract_id" not in ord_cols:
            op.add_column("order_info", sa.Column("contract_id", _UBIGINT, nullable=True))
        ord_idx = {i["name"] for i in insp.get_indexes("order_info")}
        if "idx_order_contract" not in ord_idx:
            op.create_index("idx_order_contract", "order_info", ["contract_id"])

    if insp.has_table("purchase_order"):
        po_cols = {c["name"] for c in insp.get_columns("purchase_order")}
        if "contract_id" not in po_cols:
            op.add_column("purchase_order", sa.Column("contract_id", _UBIGINT, nullable=True))
        po_idx = {i["name"] for i in insp.get_indexes("purchase_order")}
        if "idx_po_contract" not in po_idx:
            op.create_index("idx_po_contract", "purchase_order", ["contract_id"])

    if insp.has_table("auth_permission"):
        for code, name, resource, action in _CONTRACT_PERMS:
            exists = bind.execute(
                sa.text("SELECT 1 FROM auth_permission WHERE perm_code = :code LIMIT 1"),
                {"code": code},
            ).first()
            if exists is None:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO auth_permission (perm_code, perm_name, resource, action)
                        VALUES (:code, :name, :resource, :action)
                        """
                    ),
                    {"code": code, "name": name, "resource": resource, "action": action},
                )

    if insp.has_table("auth_role") and insp.has_table("auth_role_permission"):
        role_perms = {
            "sales": ["contract:write"],
            "shop_manager": ["contract:write", "contract:approve"],
            "sales_manager": ["contract:write", "contract:approve"],
            "purchaser": ["contract:purchase_write"],
            "finance": ["contract:purchase_approve"],
        }
        for role_code, codes in role_perms.items():
            for perm_code in codes:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO auth_role_permission (role_id, permission_id)
                        SELECT r.id, p.id
                        FROM auth_role r
                        INNER JOIN auth_permission p ON p.perm_code = :perm_code
                        WHERE r.role_code = :role_code
                          AND r.deleted_at = '1970-01-01 00:00:00'
                          AND NOT EXISTS (
                              SELECT 1 FROM auth_role_permission rp
                              WHERE rp.role_id = r.id AND rp.permission_id = p.id
                          )
                        """
                    ),
                    {"role_code": role_code, "perm_code": perm_code},
                )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("purchase_order"):
        po_idx = {i["name"] for i in insp.get_indexes("purchase_order")}
        if "idx_po_contract" in po_idx:
            op.drop_index("idx_po_contract", table_name="purchase_order")
        po_cols = {c["name"] for c in insp.get_columns("purchase_order")}
        if "contract_id" in po_cols:
            op.drop_column("purchase_order", "contract_id")

    if insp.has_table("order_info"):
        ord_idx = {i["name"] for i in insp.get_indexes("order_info")}
        if "idx_order_contract" in ord_idx:
            op.drop_index("idx_order_contract", table_name="order_info")
        ord_cols = {c["name"] for c in insp.get_columns("order_info")}
        if "contract_id" in ord_cols:
            op.drop_column("order_info", "contract_id")

    if insp.has_table("contract_item"):
        op.drop_table("contract_item")
    if insp.has_table("contract"):
        op.drop_table("contract")
    if insp.has_table("contract_template"):
        op.drop_table("contract_template")
