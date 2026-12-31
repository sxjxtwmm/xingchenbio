---
name: verify-erp-formal-invariants
description: >-
  Run and maintain XingChenBio ERP's real-code formal verification suites (bounded explicit-state BFS
  and exhaustive combinatorial checks) whenever changing inventory batches, FEFO allocation, sales
  returns, refunds, monthly statements, purchase returns, or supplier claims.
---

# Verify XingChenBio ERP Formal Invariants

This skill runs bounded formal verification directly against XingChenBio ERP's production Python
services (`InventoryService`, `OrderService`, `FinanceService`, `PurchaseReturnService`) over an
isolated in-memory SQLite database with real `CheckConstraint`, `UniqueConstraint`, and SQLAlchemy
transactions (`xing_chen_bio_backend/formal_verification/engine.py`).

## Sync commit and coverage check

- **Last verified sync commit:** `fa0070d9d8a6a87de172d27d9f4d713556f3cfa1`
- **Tool:** Python 3.13 + SQLAlchemy + `xing_chen_bio_backend/formal_verification/engine.py` (zero extra toolchain).

Before trusting a pass, check whether covered code changed after the sync commit:

```bash
git diff --stat fa0070d9d8a6a87de172d27d9f4d713556f3cfa1..HEAD -- \
  xing_chen_bio_backend/app/services/inventory_service.py \
  xing_chen_bio_backend/app/repositories/inventory_repo.py \
  xing_chen_bio_backend/app/services/order_service.py \
  xing_chen_bio_backend/app/services/finance_service.py \
  xing_chen_bio_backend/app/services/purchase_return_service.py \
  xing_chen_bio_backend/app/models/inventory.py \
  xing_chen_bio_backend/app/models/purchase.py
```

Also inspect working-tree edits with `git status --short`. If any covered file changed across
merges or commits that did not recheck this skill, run `/pstack:maintain-formal-verification-skill`
to audit drift before moving `sync_commit` forward.

### Coverage record

| Suite | Harness file | Covered code | Baseline status at sync commit |
| :--- | :--- | :--- | :--- |
| `inventory` | `xing_chen_bio_backend/formal_verification/verify_inventory.py` | `app/services/inventory_service.py` (`inbound_batch`, `deduct_fefo`, `deduct_specific_batch`, `lock_batch`, `unlock_batch`, `scrap_batch`, `return_to_supplier_outbound`, `restock_from_return`, `reverse_sample_outbound`), `app/models/inventory.py` (`InventoryBatch`, `InventoryLog`) | PASS (CI baseline) |
| `batch_allocation` | `xing_chen_bio_backend/formal_verification/verify_batch_allocation.py` | `app/services/inventory_service.py` (`plan_fefo_allocations`, `deduct_fefo`), `app/repositories/inventory_repo.py` (`list_fefo_candidates`), `app/services/order_service.py` (`ship_order`, `create_sales_return`, `_apply_return_dispositions`, `update_return_status`) | PASS (CI baseline) |
| `refund_state` | `xing_chen_bio_backend/formal_verification/verify_refund_state.py` | `app/services/finance_service.py` (`record_payment`, `record_refund`, `approve_refund`, `reject_refund`, `record_receivable_adjustment`, `issue_credit_memo_for_return`, `_apply_refund_posting`, `recalculate_monthly_statement`, `settle_monthly_statement`), `app/services/order_service.py` (`update_return_status`, `cancel_order`) | PASS (CI baseline) |
| `purchase_return_claim` | `xing_chen_bio_backend/formal_verification/verify_purchase_return_claim.py` | `app/services/purchase_return_service.py` (`create_return`, `approve_return`, `reject_return`, `ship_return`, `receive_return`, `close_return`, `cancel_return`, `create_claim`, `settle_claim`, `cancel_claim`), `app/models/purchase.py` (`PurchaseReturnOrder`, `SupplierClaim`, `SupplierClaimSettlement`) | PASS (CI baseline) |

## Commands

Run from `xing_chen_bio_backend/`:

```bash
# 1. Run all 4 CI formal verification suites (~8s)
python3 -m formal_verification.run_all

# 2. Run only the suite(s) matching your edit
python3 -m formal_verification.run_all --suite inventory
python3 -m formal_verification.run_all --suite batch_allocation
python3 -m formal_verification.run_all --suite refund_state
python3 -m formal_verification.run_all --suite purchase_return_claim

# 3. Run all 4 formal suites through pytest
python3 -m pytest -q formal_verification/

# 4. Export explored Mermaid stateDiagram-v2 graphs for visual inspection
python3 -m formal_verification.run_all --emit-mermaid /tmp/erp_fv_charts
```

## Properties checked (plain language)

### Suite 1: `inventory` (`INV-1` .. `INV-5`)
- **`INV-1` Batch quantity conservation:** Every batch keeps `stock_qty = available_qty + locked_qty >= 0`, and non-positive quantities are rejected. Breakage causes overselling or negative stock.
- **`INV-2` Inventory log chain:** Every `InventoryLog` row obeys `before_qty + change_qty = after_qty`, consecutive rows connect with no gap, and the cumulative sum equals `stock_qty`. Breakage destroys audit reconciliation.
- **`INV-3` Quarantine & expiry isolation:** Expired batches cannot be shipped, merged, or unlocked to sellable stock, and `-DEFECT` / `-EXPIRED` quarantine batches keep `available_qty = 0`. Breakage leaks defective or expired material into customer shipments.
- **`INV-4` Rollback atomicity:** Any failed service call leaves `inventory_batch` and `inventory_log` identical to before the call. Breakage leaves partial stock mutations after errors.
- **`INV-5` Sample reversal conservation & idempotency:** Cancelling a sample shipment restores exact outbound quantity once, routes expired reversals to `-EXPIRED` locked stock, and treats duplicate reversals as zero-effect. Breakage inflates stock or leaks expired goods.

### Suite 2: `batch_allocation` (`FEFO-1` .. `FEFO-7C`)
- **`FEFO-1` / `FEFO-2` Allocation conservation & bounds:** `plan_fefo_allocations` sums to the exact requested quantity, raises `StockShortageError` when short, never duplicates a batch, and preserves each batch's `purchase_price`. Breakage corrupts stock counts or COGS.
- **`FEFO-3` / `FEFO-4` Strict FEFO order & tie-breaking:** Earlier expiry dates are exhausted before later dates, `expire_date = None` comes last, ties break by ascending `batch_id`, and results are independent of input list permutation. Breakage leaves near-expiry stock stranded.
- **`FEFO-5` Expiry boundary filtering:** `list_fefo_candidates` and `deduct_fefo` exclude expired batches and include batches expiring today or later. Breakage ships expired batches.
- **`FEFO-6` Return-disposition split conservation:** Splitting a returned auxiliary-unit quantity across good/defect/scrap dispositions conserves exact stock quantity with zero rounding tail loss. Breakage creates phantom or missing inventory on partial inspection.
- **`FEFO-7A` / `FEFO-7B` / `FEFO-7C` Fulfillment & return caps:** Cumulative shipped quantity plus active refund-only quantity never exceeds ordered quantity, physical return quantity never exceeds shipped quantity, and order status stays consistent with shipment totals. Breakage allows double shipping or over-returning.

### Suite 3: `refund_state` (`REF-1` .. `REF-7`)
- **`REF-1` Refund record invariants:** `PENDING` refunds have `refund_time = None`, `SUCCESS` refunds have `refund_time` set, and `REJECTED` refunds release `third_party_no`. Breakage misstates financial reports or permanently blocks resubmission.
- **`REF-2` Approval threshold gating:** Manual cash refunds and non-return adjustments at or above `REFUND_APPROVAL_THRESHOLD` enter `PENDING` rather than posting immediately. Breakage bypasses manager approval.
- **`REF-3` Cash refund cap:** Cumulative `SUCCESS` cash refunds never exceed `SUCCESS` cash payments. Breakage causes direct cash overpayment.
- **`REF-4` / `REF-5` Order & return closure sync:** Refunding/adjusting keeps order `pay_status` and return closure status consistent, and cancelled unshipped orders cannot hold unsettled cash or active shipments. Breakage leaves orphaned debt or stuck returns.
- **`REF-6` / `REF-7` Monthly statement conservation:** Statement payable/paid/refunded/adjustment totals match underlying orders and payments after recalculation, confirmation, settlement, and post-statement refunds. Breakage produces wrong customer bills.

### Suite 4: `purchase_return_claim` (`PRC-1` .. `PRC-5`)
- **`PRC-1` Purchase return lifecycle & exact-once deduction:** Status timestamps (`approved_at`, `shipped_at`, `received_at`, `closed_at`, `cancelled_at`) match status, pre-ship states deduct zero stock, post-ship states deduct exactly `-total_qty`, and failed calls roll back completely. Breakage causes double stock deduction or corrupt return states.
- **`PRC-2` Batch conservation & locked-first deduction:** Batch `stock = available + locked >= 0`, log chain matches `stock_qty`, and shipping a return exhausts `locked_qty` before deducting `available_qty`. Breakage deducts sellable stock while defective quarantine stock remains.
- **`PRC-3` Supplier claim settlement conservation:** `0 <= settled_amount <= amount`, `settled_amount` equals `sum(SupplierClaimSettlement.amount)`, and `OPEN` / `PARTIAL` / `SETTLED` / `CANCELLED` states match `settled_amount` and `settled_at`. Breakage causes over-deduction from suppliers or lost receivables.
- **`PRC-4` Claim idempotency & terminal guards:** Replaying `settle_claim` with the same explicit `idempotency_key` and payload does not double-settle; reusing that key with a different amount raises `ConflictError`; terminal returns/claims reject duplicate shipping, settlement, or cancellation. Breakage causes double supplier deductions on retries.
- **`PRC-5` Return-to-claim cross-document consistency:** No non-`CANCELLED` `SupplierClaim` may reference a `PurchaseReturnOrder` in `CANCELLED` or `REJECTED` status. Breakage leaves an active or settled monetary claim whose underlying physical return was rejected or cancelled.

## Bounds, assumptions, and what is NOT covered

- **Bounded finite state spaces:** Each BFS suite explores fixed small batch/order/return counts and bounded depths (`max_depth` 4–5, `max_states` 300–500) with representative discrete quantities and amounts (`40/60/100`, `30/40/50/60/100`). A pass proves every interleaving inside those bounds, not unbounded concurrency or arbitrary schemas.
- **Single-threaded SQLite vs MySQL InnoDB:** Real SQLAlchemy models, `CheckConstraint`s, and transactions execute in in-memory SQLite (`StaticPool`). MySQL InnoDB multi-connection MVCC race conditions, lock-wait timeouts, and deadlocks are **not** proven here.
- **Unverified areas (outside current suites):**
  - `PurchaseService` (`app/services/purchase_service.py`) purchase-order receiving and partial inbound conservation.
  - `DeliveryType.DROP_SHIP` fulfillment paths and `mark_completed` shortcuts.
  - Multi-worker / Redis distributed idempotency races.

## Historical finding resolved

- **`PRC-5` (resolved in working tree on branch `feature/account-create-script-20261229`):** Previously, `reject_return` and `cancel_return` in `app/services/purchase_return_service.py` did not guard against active linked `SupplierClaim` rows. Fixed by adding `_assert_no_active_claims` inside `PurchaseReturnService._transition` before mutating status to `REJECTED` or `CANCELLED`, and locking `PurchaseReturnOrder` in `_validate_claim_refs`. Once this change is committed, advance `sync_commit` above to that commit SHA.

## Triaging failures and updating verification

1. **Replay the counterexample against the real code.** Every step in `Counterexample.steps` calls a production service method directly. If every step is reachable through the API/service contract, it is a **real product bug** — report it and fix the product code, never weaken the invariant.
2. **Identify harness drift.** A failure is harness drift only if a changed schema/method signature, an intentionally changed business promise (evidenced by tests/commits), or a harness setup error makes the step impossible in production.
3. **Update and prove the check can still fail.** When updating a harness for an intentional promise change, temporarily inject a scratch break in the guarded code, confirm the suite catches it, revert the scratch break, confirm the suite returns to baseline, and **only then** update `sync_commit` in this file.
4. **After merges or multi-commit refactors**, run `/pstack:maintain-formal-verification-skill` to audit all 4 suites against every intervening commit.
