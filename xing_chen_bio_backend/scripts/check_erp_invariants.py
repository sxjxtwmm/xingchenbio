#!/usr/bin/env python3
"""Mechanical ERP invariant & architecture linter.

Replaces prose policy notes with executable static + metadata checks:
1. Stock deduction boundary: OrderService.create_order never pre-locks or pre-deducts stock;
   OrderService never calls lock_batch / unlock_batch (batch lock is quality freeze only).
2. Batch locking guard: InventoryService.lock_batch / unlock_batch & BatchLockSchema default
   ref_type != ORDER and reject ORDER reservation.
3. Permission boundary:
   - /deliveries* write routes require `fulfillment:ship`;
   - Only `warehouse` among preset roles holds `fulfillment:ship`;
   - `finance` preset role does NOT hold `finance:approve`;
   - `sales` preset role has zero overlap with `SUPPLIER_SOURCE_VIEW_PERMS`.
4. Refund approval threshold default in BaseConfig is Decimal("1000").
5. Database CHECK constraints exist on core ORM tables.
6. Frontend contracts: zero `Record<string, unknown>` in `frontend/src/api/`, zero `v-html`
   in `frontend/src/`, zero hardcoded role-name auth checks in `frontend/src/views/`.

Exit code 0 on pass, 1 with exact violation details on failure.
"""

from __future__ import annotations

import ast
import inspect
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _calls_in_ast(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            if isinstance(child.func, ast.Attribute):
                names.add(child.func.attr)
            elif isinstance(child.func, ast.Name):
                names.add(child.func.id)
    return names


def check_order_service_stock_boundaries(errors: list[str]) -> None:
    path = BACKEND_ROOT / "app/services/order_service.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    order_cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "OrderService"),
        None,
    )
    if order_cls is None:
        errors.append("OrderService class not found in app/services/order_service.py")
        return

    all_order_calls = _calls_in_ast(order_cls)
    for forbidden in ("lock_batch", "unlock_batch"):
        if forbidden in all_order_calls:
            errors.append(
                f"Invariant breach: OrderService calls {forbidden}() — batch locking is quality/pending-review freeze only, never order reservation."
            )

    create_order_fn = next(
        (
            n
            for n in order_cls.body
            if isinstance(n, ast.FunctionDef) and n.name == "create_order"
        ),
        None,
    )
    if create_order_fn is None:
        errors.append("OrderService.create_order not found")
        return
    create_calls = _calls_in_ast(create_order_fn)
    for forbidden in ("deduct_fefo", "deduct_specific_batch", "inbound_batch", "lock_batch"):
        if forbidden in create_calls:
            errors.append(
                f"Invariant breach: OrderService.create_order calls {forbidden}() — stock must only be deducted on actual shipment."
            )


def _order_service_method_calls() -> dict[str, set[str]]:
    path = BACKEND_ROOT / "app/services/order_service.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    order_cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "OrderService"),
        None,
    )
    if order_cls is None:
        return {}
    return {
        n.name: _calls_in_ast(n)
        for n in order_cls.body
        if isinstance(n, ast.FunctionDef)
    }


def check_fulfillment_route_permissions(errors: list[str]) -> None:
    """Enforce warehouse stock-execution authority on fulfillment write routes.

    Catches recurring RBAC regressions where a new `/returns/<id>/...` or
    `/samples/<id>/...` write route only uses `@require_perm('fulfillment:return')`
    (which sales / shop_manager hold) without gating warehouse execution via
    `@require_perm('fulfillment:ship')`, `@require_any_perm('fulfillment:ship',
    'inventory:write')`, or `OrderService._assert_stock_execution_perm(...)`.
    """
    path = BACKEND_ROOT / "app/api/v1/fulfillment.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    service_methods = _order_service_method_calls()
    stock_perms = {"fulfillment:ship", "inventory:write"}

    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        route_path = None
        is_write = False
        perms: set[str] = set()
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            if isinstance(dec.func, ast.Attribute) and dec.func.attr in {"post", "put", "patch", "delete"}:
                is_write = True
                if dec.args and isinstance(dec.args[0], ast.Constant):
                    route_path = str(dec.args[0].value)
            elif isinstance(dec.func, ast.Name) and dec.func.id in {"require_perm", "require_any_perm"}:
                for arg in dec.args:
                    if isinstance(arg, ast.Constant):
                        perms.add(str(arg.value))
        if not is_write or not route_path:
            continue

        if route_path.startswith("/deliveries"):
            if "fulfillment:ship" not in perms:
                errors.append(
                    f"Permission breach: {path.name}:{node.name} ({route_path}) missing @require_perm('fulfillment:ship')."
                )
        elif route_path.startswith("/returns") or (
            route_path.startswith("/samples/") and route_path != "/samples"
        ):
            if perms & stock_perms:
                continue
            called_service_methods = [
                m for m in _calls_in_ast(node) if m in service_methods
            ]
            has_service_gate = any(
                "_assert_stock_execution_perm" in service_methods[m]
                for m in called_service_methods
            )
            if not has_service_gate:
                errors.append(
                    f"Permission breach: {path.name}:{node.name} ({route_path}) lacks warehouse stock-execution gate "
                    "(requires @require_any_perm('fulfillment:ship', 'inventory:write') or OrderService._assert_stock_execution_perm)."
                )


def check_mcp_security_boundaries(errors: list[str]) -> None:
    """Ensure MCP server never exposes blocked stock-execution or financial-mutation paths."""
    mcp_dir = BACKEND_ROOT / "app/mcp"
    mcp_route = BACKEND_ROOT / "app/api/v1/mcp.py"
    if not mcp_dir.is_dir() or not mcp_route.is_file():
        return

    forbidden_calls = {
        "ship_order",
        "ship_order_batch",
        "sign_delivery",
        "update_return_status",
        "update_sample_status",
        "inbound_batch",
        "inbound_batches_bulk",
        "deduct_fefo",
        "deduct_specific_batch",
        "lock_batch",
        "unlock_batch",
        "scrap_batch",
        "return_to_supplier_outbound",
        "record_payment",
        "record_refund",
        "approve_refund",
        "reject_refund",
        "record_receivable_adjustment",
        "settle_brush_cost",
        "confirm_monthly_statement",
        "settle_monthly_statement",
        "delete_order",
        "cancel_order",
        "delete_customer",
        "merge_customers",
    }

    for py_file in sorted(mcp_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        calls = _calls_in_ast(tree)
        bad = sorted(calls & forbidden_calls)
        if bad:
            errors.append(
                f"MCP security breach: {py_file.relative_to(REPO_ROOT)} calls blocked high-risk service(s): {bad}"
            )
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg in {"auto_store", "paid"} and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        errors.append(
                            f"MCP safety breach: {py_file.relative_to(REPO_ROOT)} passes {kw.arg}=True"
                        )

    tools_file = mcp_dir / "tools.py"
    if tools_file.is_file():
        tools_calls = _calls_in_ast(
            ast.parse(tools_file.read_text(encoding="utf-8"), filename=str(tools_file))
        )
        if "_mask_supplier_source" not in tools_calls:
            errors.append(
                "MCP security breach: app/mcp/tools.py must enforce _mask_supplier_source on inventory tools."
            )

    route_tree = ast.parse(mcp_route.read_text(encoding="utf-8"), filename=str(mcp_route))
    route_fns = [n for n in route_tree.body if isinstance(n, ast.FunctionDef) and n.decorator_list]
    for fn in route_fns:
        has_auth = any(
            (isinstance(d, ast.Name) and d.id == "require_auth")
            or (isinstance(d, ast.Call) and isinstance(d.func, ast.Name) and d.func.id in {"require_perm", "require_any_perm", "require_super_admin"})
            for d in fn.decorator_list
        )
        if not has_auth:
            errors.append(
                f"MCP security breach: app/api/v1/mcp.py:{fn.name} missing @require_auth decorator."
            )


def check_ci_and_formal_verifier(errors: list[str]) -> None:
    fv_dir = BACKEND_ROOT / "formal_verification"
    for fname in ("run_all.py", "verify_inventory.py", "verify_batch_allocation.py", "verify_refund_state.py"):
        if not (fv_dir / fname).is_file():
            errors.append(f"Formal verification module missing: formal_verification/{fname}")

    ci_path = REPO_ROOT / ".github/workflows/ci.yml"
    if not ci_path.is_file():
        errors.append("CI workflow missing: .github/workflows/ci.yml")
        return
    ci_txt = ci_path.read_text(encoding="utf-8")
    for required_cmd in ("check_erp_invariants.py", "pytest", "formal_verification.run_all"):
        if required_cmd not in ci_txt:
            errors.append(f"CI workflow missing required verification gate: {required_cmd}")


def check_rbac_templates_and_config(errors: list[str]) -> None:
    from app.core.constants import InventoryRefType
    from app.core.permissions import PRESET_ROLE_TEMPLATES, SUPPLIER_SOURCE_VIEW_PERMS
    from app.schemas.inventory import BatchLockSchema
    from app.services.inventory_service import InventoryService

    perms_by_role = {
        str(tpl["role_code"]): set(tpl.get("perms", []))  # type: ignore[arg-type]
        for tpl in PRESET_ROLE_TEMPLATES
    }
    ship_roles = {role for role, perms in perms_by_role.items() if "fulfillment:ship" in perms}
    if ship_roles != {"warehouse"}:
        errors.append(
            f"Permission breach: preset roles with fulfillment:ship must be {{'warehouse'}}, got {ship_roles}."
        )
    if "finance:approve" in perms_by_role.get("finance", set()):
        errors.append(
            "Permission breach: preset `finance` role must NOT hold `finance:approve` (segregation of duties)."
        )
    sales_supplier_overlap = perms_by_role.get("sales", set()) & set(SUPPLIER_SOURCE_VIEW_PERMS)
    if sales_supplier_overlap:
        errors.append(
            f"Permission breach: preset `sales` role overlaps SUPPLIER_SOURCE_VIEW_PERMS: {sales_supplier_overlap}."
        )
    purchase_contract_perms = {"contract:purchase_write", "contract:purchase_approve"}
    for sales_role in ("sales", "shop_manager", "sales_manager"):
        leaked = perms_by_role.get(sales_role, set()) & purchase_contract_perms
        if leaked:
            errors.append(
                f"Permission breach: preset `{sales_role}` role must NOT hold purchase contract perms: {sorted(leaked)}."
            )

    # Batch lock default must not be ORDER
    if BatchLockSchema.model_fields["ref_type"].default == InventoryRefType.ORDER.value:
        errors.append("BatchLockSchema.ref_type must not default to ORDER.")
    for fn_name in ("lock_batch", "unlock_batch"):
        sig = inspect.signature(getattr(InventoryService, fn_name))
        if sig.parameters["ref_type"].default == InventoryRefType.ORDER.value:
            errors.append(f"InventoryService.{fn_name} ref_type must not default to ORDER.")

    # Refund approval threshold default check (when env var is not overriding it)
    if "REFUND_APPROVAL_THRESHOLD" not in os.environ:
        from app.config import BaseConfig

        if BaseConfig.REFUND_APPROVAL_THRESHOLD != Decimal("1000"):
            errors.append(
                f"Config breach: BaseConfig.REFUND_APPROVAL_THRESHOLD expected Decimal('1000'), got {BaseConfig.REFUND_APPROVAL_THRESHOLD!r}."
            )


def check_orm_check_constraints(errors: list[str]) -> None:
    import app.models  # noqa: F401
    from app.extensions import db

    expected: dict[str, set[str]] = {
        "inventory_batch": {"chk_batch_qty"},
        "inventory_log": {"chk_inv_log_qty"},
        "order_item": {
            "chk_oi_line_type",
            "chk_oi_qty_pos",
            "chk_oi_cost_nonneg",
            "chk_oi_free_line_zero_price",
        },
        "delivery_note": {"chk_dn_type_wh"},
        "logistics_trace": {"chk_lt_state", "chk_lt_terminal"},
        "sales_return_item": {"chk_sri_invariants"},
        "sales_return_disposition": {"chk_srd_invariants"},
        "order_payment": {"chk_pay_amount_pos"},
        "refund": {"chk_refund_amount_pos"},
        "monthly_statement": {"chk_ms_amounts_nonneg"},
        "contract_template": {"chk_ct_tpl_direction", "chk_ct_tpl_type"},
        "contract": {
            "chk_ct_direction",
            "chk_ct_type",
            "chk_ct_party_dir",
            "chk_ct_amounts_nonneg",
        },
        "contract_item": {"chk_cti_qty_pos", "chk_cti_price_nonneg"},
    }
    for table_name, required_names in expected.items():
        table = db.metadata.tables.get(table_name)
        if table is None:
            errors.append(f"ORM table missing: {table_name}")
            continue
        actual_names = {
            c.name for c in table.constraints if getattr(c, "sqltext", None) is not None
        }
        missing = required_names - actual_names
        if missing:
            errors.append(
                f"DB CHECK constraint missing on `{table_name}`: {sorted(missing)}"
            )


def check_frontend_contracts(errors: list[str]) -> None:
    fe_src = REPO_ROOT / "frontend/src"
    if not fe_src.exists():
        return

    api_dir = fe_src / "api"
    for ts_file in sorted(api_dir.glob("*.ts")):
        txt = ts_file.read_text(encoding="utf-8")
        if "Record<string, unknown>" in txt:
            errors.append(
                f"Frontend API contract breach: weak `Record<string, unknown>` in {ts_file.relative_to(REPO_ROOT)}"
            )

    for vue_file in sorted(fe_src.rglob("*.vue")):
        txt = vue_file.read_text(encoding="utf-8")
        if re.search(r"\bv-html\b", txt):
            errors.append(
                f"Frontend security breach: `v-html` detected in {vue_file.relative_to(REPO_ROOT)}"
            )

    views_dir = fe_src / "views"
    role_hardcode_re = re.compile(r"""["'](general_manager|sales_manager)["']""")
    for vue_file in sorted(views_dir.rglob("*.vue")):
        txt = vue_file.read_text(encoding="utf-8")
        if role_hardcode_re.search(txt):
            errors.append(
                f"Frontend RBAC breach: hardcoded role name in {vue_file.relative_to(REPO_ROOT)} — use authStore capability/perm getters."
            )


def check_alembic_revisions(errors: list[str]) -> None:
    versions_dir = BACKEND_ROOT / "migrations/versions"
    if not versions_dir.is_dir():
        return
    rev_re = re.compile(r"""^revision\s*(?::[^=]+)?=\s*["']([^"']+)["']""", re.MULTILINE)
    for py_file in sorted(versions_dir.glob("*.py")):
        if py_file.name.startswith("__"):
            continue
        txt = py_file.read_text(encoding="utf-8")
        m = rev_re.search(txt)
        if not m:
            errors.append(f"Alembic migration missing revision id: {py_file.name}")
            continue
        rev = m.group(1)
        if len(rev) > 32:
            errors.append(
                f"Alembic revision id exceeds VARCHAR(32) limit ({len(rev)} chars): {py_file.name} -> {rev}"
            )


def check_contract_service_boundaries(errors: list[str]) -> None:
    path = BACKEND_ROOT / "app/services/contract_service.py"
    if not path.is_file():
        errors.append("ContractService file missing: app/services/contract_service.py")
        return
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    cls = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ContractService"),
        None,
    )
    if cls is None:
        errors.append("ContractService class not found in app/services/contract_service.py")
        return
    calls = _calls_in_ast(cls)
    for forbidden in (
        "deduct_fefo",
        "deduct_specific_batch",
        "lock_batch",
        "unlock_batch",
        "inbound_batch",
    ):
        if forbidden in calls:
            errors.append(
                f"Invariant breach: ContractService calls {forbidden}() — contracts must never deduct, lock, or inbound inventory."
            )


def main() -> int:
    errors: list[str] = []
    check_order_service_stock_boundaries(errors)
    check_contract_service_boundaries(errors)
    check_fulfillment_route_permissions(errors)
    check_rbac_templates_and_config(errors)
    check_orm_check_constraints(errors)
    check_alembic_revisions(errors)
    check_frontend_contracts(errors)
    check_mcp_security_boundaries(errors)
    check_ci_and_formal_verifier(errors)

    if errors:
        print("ERP invariant linter FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print("ERP invariant linter PASSED (all static, RBAC, config, DB CHECK, and frontend checks OK).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
