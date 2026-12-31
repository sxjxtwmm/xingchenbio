"""Pytest entrypoint for XingChenBio ERP formal verification suites.

Run via:
    cd xing_chen_bio_backend && python3 -m pytest -q formal_verification/
"""

from __future__ import annotations

from formal_verification.verify_batch_allocation import run_batch_allocation_verification
from formal_verification.verify_inventory import run_inventory_verification
from formal_verification.verify_purchase_return_claim import run_purchase_return_claim_verification
from formal_verification.verify_refund_state import run_refund_state_verification


def test_formal_inventory_deduction_invariants() -> None:
    report = run_inventory_verification()
    assert report.passed, report.format_text()


def test_formal_batch_allocation_fefo_invariants() -> None:
    report = run_batch_allocation_verification()
    assert report.passed, report.format_text()


def test_formal_refund_state_and_statement_invariants() -> None:
    report = run_refund_state_verification()
    assert report.passed, report.format_text()


def test_formal_purchase_return_and_claim_invariants() -> None:
    report = run_purchase_return_claim_verification()
    assert report.passed, report.format_text()
