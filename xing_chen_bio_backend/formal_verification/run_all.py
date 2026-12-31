"""CLI entrypoint to run all XingChenBio ERP formal verification suites.

Usage:
    cd xing_chen_bio_backend && python3 -m formal_verification.run_all
    cd xing_chen_bio_backend && python3 -m formal_verification.run_all --suite inventory
    cd xing_chen_bio_backend && python3 -m formal_verification.run_all --emit-mermaid /tmp/erp_fv_charts
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

from formal_verification.engine import SuiteReport
from formal_verification.verify_batch_allocation import run_batch_allocation_verification
from formal_verification.verify_inventory import run_inventory_verification
from formal_verification.verify_purchase_return_claim import run_purchase_return_claim_verification
from formal_verification.verify_refund_state import run_refund_state_verification

DEFAULT_SUITES = (
    "inventory",
    "batch_allocation",
    "refund_state",
    "purchase_return_claim",
)

SUITES = {
    "inventory": run_inventory_verification,
    "batch_allocation": run_batch_allocation_verification,
    "refund_state": run_refund_state_verification,
    "purchase_return_claim": run_purchase_return_claim_verification,
}


def run_selected_suites(names: list[str]) -> list[SuiteReport]:
    return [SUITES[name]() for name in names]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="XingChenBio ERP Formal Verification (Real-Code BFS + Exhaustive Combinatorial Checks)"
    )
    parser.add_argument(
        "--suite",
        action="append",
        choices=list(SUITES.keys()),
        help="Run only specified suite(s); default runs all four suites.",
    )
    parser.add_argument(
        "--all",
        dest="run_all_suites",
        action="store_true",
        help="Run all registered suites (same as default).",
    )
    parser.add_argument(
        "--emit-mermaid",
        type=str,
        default="",
        help="Optional directory to write explored Mermaid stateDiagram-v2 (.mmd) charts.",
    )
    args = parser.parse_args(argv)
    if args.suite:
        selected = args.suite
    elif args.run_all_suites:
        selected = list(SUITES.keys())
    else:
        selected = list(DEFAULT_SUITES)

    t0 = time.monotonic()
    reports = run_selected_suites(selected)
    elapsed = time.monotonic() - t0

    out_dir = Path(args.emit_mermaid) if args.emit_mermaid else None
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)

    all_passed = True
    for key, rep in zip(selected, reports):
        print(rep.format_text())
        print()
        if not rep.passed:
            all_passed = False
        if out_dir is not None and rep.mermaid_chart:
            (out_dir / f"{key}.mmd").write_text(rep.mermaid_chart + "\n", encoding="utf-8")

    total_states = sum(r.states_explored for r in reports)
    total_trans = sum(r.transitions_checked for r in reports)
    total_inputs = sum(r.inputs_checked for r in reports)
    total_violations = sum(len(r.violations) for r in reports)
    print(
        f"Summary: suites={len(reports)}, states={total_states}, transitions={total_trans}, "
        f"inputs={total_inputs}, violations={total_violations}, elapsed={elapsed:.2f}s"
    )
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
