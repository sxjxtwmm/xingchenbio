---
name: verify-erp-invariants
description: "Formally verify XingChenBio ERP core invariants across inventory deduction, FEFO batch allocation, return-disposition splits, and the refund/statement state machine by running exhaustive bounded BFS model checking and combinatorial verification directly against the real Flask/SQLAlchemy services. Use whenever editing inventory_service.py, inventory_repo.py, order_service.py (shipping/returns/cancel/samples), finance_service.py (payments/refunds/adjustments/statements), or InventoryBatch constraints."
---

# Verify XingChenBio ERP Core Invariants

Run exhaustive bounded state-space model checking (BFS over real SQLAlchemy transactions with in-memory SQLite snapshots) and exhaustive combinatorial input checks directly against the real Python services in `xing_chen_bio_backend/app/`.

Unlike unit tests that only exercise hand-picked scenarios, this verifier enumerates **every reachable action ordering and bounded input combination** and reports the **shortest reproducible counterexample** in plain domain terms whenever an invariant breaks.

## 1. Check whether your change touches verified code

If your change modifies any file or function in the coverage table below — or introduces a new writer to `inventory_batch`, `inventory_log`, `order_item_batch`, `refund`, `order_payment`, `sales_return_note`, or `monthly_statement` — you **must** run this skill before finishing.

### Coverage & Sync Record

- **Last verified git HEAD:** `756ebdf26d918b0a9b5f6cbac4ab08cee8ad5172` (verified on the dirty working tree recorded by the exact SHA-256 hashes below; after committing, advance this HEAD and refresh hashes only after confirming the verification still describes the new code).
- **Covered files & functions:**

| Suite | File | Covered Functions / Constraints | Sync SHA-256 (prefix) |
| --- | --- | --- | --- |
| `inventory` | `xing_chen_bio_backend/app/services/inventory_service.py` | `inbound_batch`, `deduct_fefo`, `deduct_specific_batch`, `lock_batch`, `unlock_batch`, `scrap_batch`, `return_to_supplier_outbound`, `restock_from_return`, `reverse_sample_outbound` | `af9865618902` |
| `inventory` | `xing_chen_bio_backend/app/models/inventory.py` | `InventoryBatch` (`chk_batch_qty`), `InventoryLog` | `3b60d6408097` |
| `batch_allocation` | `xing_chen_bio_backend/app/services/inventory_service.py` | `plan_fefo_allocations`, `deduct_fefo` | `af9865618902` |
| `batch_allocation` | `xing_chen_bio_backend/app/repositories/inventory_repo.py` | `InventoryRepository.list_fefo_candidates` | `d7e0e3556e03` |
| `batch_allocation` | `xing_chen_bio_backend/app/services/order_service.py` | `ship_order`, `create_sales_return`, `_apply_return_dispositions`, `update_return_status` | `38f3583ec50c` |
| `refund_state` | `xing_chen_bio_backend/app/services/finance_service.py` | `record_payment`, `record_refund`, `approve_refund`, `reject_refund`, `record_receivable_adjustment`, `issue_credit_memo_for_return`, `_apply_refund_posting`, `recalculate_monthly_statement`, `confirm_monthly_statement`, `settle_monthly_statement` | `d19a79714581` |
| `refund_state` | `xing_chen_bio_backend/app/services/order_service.py` | `update_return_status`, `cancel_order` | `38f3583ec50c` |

To see if covered code drifted since the last sync, inspect `git diff 756ebdf26d918b0a9b5f6cbac4ab08cee8ad5172 -- xing_chen_bio_backend/app/services/inventory_service.py xing_chen_bio_backend/app/repositories/inventory_repo.py xing_chen_bio_backend/app/services/order_service.py xing_chen_bio_backend/app/services/finance_service.py xing_chen_bio_backend/app/models/inventory.py` or compare `shasum -a 256` against the prefixes above. If covered code changed without being re-checked, run `/maintain-formal-verification-skill`.

## 2. Run the verification

Requires Python 3.11+ with the existing backend dependencies (Python 3.13 + SQLAlchemy 2.1 + Flask 3.1 + pytest 8.4; zero external solvers or JVM required, runs offline in ~7 seconds):

```sh
# Run all three suites (recommended)
cd xing_chen_bio_backend && python3 -m formal_verification.run_all

# Run a single suite while iterating
cd xing_chen_bio_backend && python3 -m formal_verification.run_all --suite inventory
cd xing_chen_bio_backend && python3 -m formal_verification.run_all --suite batch_allocation
cd xing_chen_bio_backend && python3 -m formal_verification.run_all --suite refund_state

# Optional: emit Mermaid stateDiagram-v2 graphs into a scratch folder outside the repo
cd xing_chen_bio_backend && python3 -m formal_verification.run_all --emit-mermaid /tmp/erp_fv_charts

# Or run via pytest
cd xing_chen_bio_backend && python3 -m pytest -q formal_verification/
```

Exit code `0` means every invariant across all selected suites holds within bounds; exit code `1` prints every violated invariant ID, business harm, and shortest step-by-step counterexample.

## 3. Verified invariants (plain-language promises & harms)

### Suite 1 — `inventory` (`formal_verification/verify_inventory.py`)
- **`INV-1` 批次三元守恒**：每一批次在任何时刻都满足 `stock_qty = available_qty + locked_qty` 且三者均非负，且扣减/报废/退供/回库拒绝非正数量。*违背危害*：产生负库存、超卖或盘点账实不符。
- **`INV-2` 流水台账守恒**：每一批每条 `InventoryLog` 都满足 `after_qty = before_qty + change_qty`、前后结存连续，且全部流水之和严格等于批次当前 `stock_qty`。*违背危害*：存在静默篡改库存，财务成本与实物台账无法溯源对账。
- **`INV-3` 隔离与效期边界**：`-DEFECT` / `-EXPIRED` 隔离批次永远满足 `available_qty = 0` 且禁止解锁或合批入库；已过期批次（`expire_date < today`）永不被 FEFO 或指定批次出库选中、禁止解锁与合批入库，且过期退货/打样取消回库必须落入 `-EXPIRED` 锁定隔离批次。*违背危害*：过期或次品原料重新流入可售池发给客户。
- **`INV-4` 失败事务原子回滚**：任何抛出业务/缺货/冲突异常的库存写操作都不得留下半写批次或残留流水。*违背危害*：异常请求留下脏库存与孤儿流水。
- **`INV-5` 打样取消回库守恒与幂等**：已寄出打样单取消时精确回补净扣减量，重复调用 `reverse_sample_outbound` 必须幂等返回 `0`（含跨效期场景）。*违背危害*：重复取消凭空虚增库存。

### Suite 2 — `batch_allocation` (`formal_verification/verify_batch_allocation.py`)
- **`FEFO-1` 分配总量精确守恒**：当有效可售总量 `>= Q > 0` 时，`plan_fefo_allocations` 返回的切片数量之和严格等于 `Q`；总量不足时必须抛出 `StockShortageError`；非正需求量必须抛出 `BusinessError`。*违背危害*：少扣、多扣或超卖负库存。
- **`FEFO-2` 单批唯一且不越界**：分配切片中每个 `batch_id` 最多出现一次，`0 < slice.qty <= batch.available_qty`，且 `cost_price` 严格等于该批次 `purchase_price`。*违背危害*：单批超扣或 COGS 成本取错批次采购底价。
- **`FEFO-3` 严格 FEFO 前缀最优性**：按 `(expire_date is None, expire_date, id)` 升序，任意更晚到期批次被分配时，所有更早到期且有可用库存的批次必须已被完全耗尽。*违背危害*：近效期批次滞留过期报废。
- **`FEFO-4` 输入排列无关性**：任意打乱候选批次输入顺序，分配切片与成本结果完全一致（含 4 位小数精度）。*违背危害*：查询行序变化导致出库批次和成本漂移。
- **`FEFO-5` 数据库效期与隔离过滤边界**：`list_fefo_candidates` / `deduct_fefo` 排除 `expire_date < today` 与 `available_qty = 0` 的批次，放行 `expire_date == today`，并将 `expire_date is None` 排在所有有期批次之后。*违背危害*：过期或次品锁定库存被兜底发出。
- **`FEFO-6` 退货质检多段拆分尾差守恒**：多段处置（良品/次品隔离/报废）在非整数单位换算（如 `unit_conversion=0.3333`）下，处置明细库存之和、`actual_qty` 以及实增库存+报废量严格等于整行折算基准总量，且处置合计不等于退货量时必须拦截。*违背危害*：长期累积舍入尾差或少入库却全额退款。
- **`FEFO-7A` 退货数量上限**：实物退货总量 `<=` 已发数量，且实物退货 + 仅退款总量 `<=` 订单数量。*违背危害*：未发货品被实物回库虚增库存，或订单被超额退货。
- **`FEFO-7B` 发货不越界与批次归集一致**：`ship_order` 不得发出已被仅退款占用的未发数量，且 `OrderItemBatch` 合计严格等于累计实发数量。*违背危害*：已退货款部分继续发出，或 COGS 与发货数量脱节。
- **`FEFO-7C` DELIVERED 状态真实完备**：未勾选 `mark_completed` 时，订单处于 `DELIVERED` 状态必须满足 `shipped + active_refund_only >= order_qty`；全额实物发货后必须推进为 `DELIVERED`。*违背危害*：仅退款单被驳回后订单永久锁死在 `DELIVERED`，剩余未发货物无法继续发出。

### Suite 3 — `refund_state` (`formal_verification/verify_refund_state.py`)
- **`REF-1` 退款状态机与终态不可逆**：达审批阈值进入 `PENDING`（`refund_time=None`），低于阈值直通 `SUCCESS`（`refund_time!=None`）；仅允许 `PENDING -> SUCCESS | REJECTED`；`SUCCESS` 与 `REJECTED` 为严格终态（重复同操作幂等，反向操作必须报错）；`REJECTED` 必须释放 `third_party_no=None`。*违背危害*：已驳回退款被重新出账、已入账退款被回退，或外部流水号永久锁死。
- **`REF-2` 待审零副作用**：处于 `PENDING` 的退款或应收调整不得提前改变 `order.pay_status`、累计退款/贷项金额、退货单状态或对账单余额。*违背危害*：未审批通过即冲账或误判客户已结清。
- **`REF-3` 资金与应收三重守恒**：任何状态下均满足 `0 <= cash_refunded <= cash_paid`、`cash_refunded + credit_memo_total <= order.pay_amount` 且 `net_cash_paid <= receivable`。*违背危害*：退出现金多于实收现金、重复退款/冲减导致应收为负，或已收现部分误挂应收冲减。
- **`REF-4` 退货单可退上限与关闭门禁**：单张退货单累计 `SUCCESS` 退款 `<=` 退货单可退上限；实物退货单未完成质检入库（`STORED`）前绝不关闭为 `REFUNDED`；已驳回退货单上不存在未驳回/已成功的关联退款。*违背危害*：跳过仓库质检入库直接关闭退货导致库存永不回补。
- **`REF-5` 订单付款状态同步**：`order.pay_status` 始终与实时 `net_cash_paid` / `receivable` 一致（`net_cash_paid == 0` 或 `< receivable` 为 `UNPAID`，`net_cash_paid > 0` 且 `>= receivable` 为 `PAID`）。*违背危害*：已全额退款仍显示已付，或结清后长期挂未付。
- **`REF-6` 月结对账单汇总与状态守恒**：账单金额字段均非负；`status == SETTLED` 当且仅当 `unpaid_amount == 0`；草稿账单头汇总与底层订单实收/应收台账严格同步；`settle_monthly_statement` 不得超收。*违背危害*：账单欠款为 0 却卡在未结清形成核销死锁，或超额分摊收款。
- **`REF-7` 已取消订单洁净性**：`CANCELLED` 订单绝不持有净实收现金、待审退款、已发记录或有效月结账单挂载。*违背危害*：货款或发运记录挂在已作废订单上导致账务永久失真。

## 4. Known baseline findings (do NOT weaken invariants to hide them)

As of the sync record above, **all 3 suites (`inventory`, `batch_allocation`, `refund_state`) pass completely with 0 violations across all 21 invariants** (the two initial findings `INV-5` and `FEFO-7C` were fixed and locked down with integration regression tests in `xing_chen_bio_backend/tests/integration/test_formal_bugfixes_20261224.py`).

When you run this skill after editing code:
- **Any violation** is a real regression or new invariant break — investigate immediately without weakening the invariant.

## 5. Telling a real bug from a verification error

Because every transition runs the **actual production Flask/SQLAlchemy service**, a counterexample cannot come from an out-of-date paper model — the reported sequence actually happened in Python + SQLite. Still check two possibilities before declaring a code bug:

1. **Precondition mismatch**: Did the verifier call a service method directly with inputs that the HTTP Pydantic schema forbids (for example, negative `qty` on `lock_batch` where `BatchLockSchema` enforces `qty > 0`)? If so, tighten the action generator in `formal_verification/` and document the schema precondition under Assumptions.
2. **Intentional policy change**: Did a new commit deliberately change the business promise (backed by doc comments, tests, or business sign-off)? If so, update the invariant in `formal_verification/` and its plain-language description in Section 3, citing the change.
3. **Otherwise, it is a real bug**: Replay the shortest counterexample steps printed by `run_all.py`, identify the missing guard or bad state transition in `app/services/`, and report it without weakening the invariant.

## 6. Bounds, assumptions, and what is NOT covered

- **Finite bounds**: `inventory` checks 2 initial batches (+ dynamic `-DEFECT`/`-EXPIRED`) up to BFS depth 4 (max 350 states); `batch_allocation` exhaustively checks 3-batch Cartesian FEFO (`729` configs x all quantities) + 4-batch fractional permutations (`24`) + 3-box `0.3333` disposition splits + 3kg order fulfillment BFS depth 4; `refund_state` checks single-order refund/adjustment/return/statement BFS depth 5 (max 500 states) with discrete amounts (`30/40/50/60/100`) and threshold `50.00`.
- **Single-connection SQLite**: All BFS runs execute serially against in-memory SQLite (`StaticPool`). Multi-connection **MySQL InnoDB MVCC races, gap-lock deadlocks, and concurrent read-snapshot anomalies** are NOT covered (verify those with multi-thread MySQL tests).
- **Schema preconditions**: HTTP Pydantic validation (`qty > 0` for `lock_batch`/`unlock_batch`, `ReturnDispositionInput` allowing only `GOOD_RESTOCK`/`DEFECT_QUARANTINE`/`SCRAP`) is assumed at the API boundary; direct Python service calls bypassing schemas for `lock_batch`/`unlock_batch` with `qty <= 0` are not guarded inside the service.
- **Not covered**: Drop-ship (`DeliveryType.DROP_SHIP`) multi-supplier cost snapshots, multi-order FIFO monthly statement allocation across 3+ orders simultaneously, and frontend UI state transitions.

## 7. Updating the verification after intentional changes

1. Update the relevant action generator or invariant in `xing_chen_bio_backend/formal_verification/`.
2. Run `cd xing_chen_bio_backend && python3 -m formal_verification.run_all` and verify all invariants behave as expected.
3. Introduce a temporary scratch break in the newly guarded code, re-run `run_all`, confirm the verifier catches it with a clear counterexample, then revert the scratch break and re-run.
4. Only after confirming the verifier faithfully describes the new code, update the **Last verified git HEAD**, **Sync SHA-256** table, and **Known baseline findings** in this `SKILL.md`.
