"""Reusable explicit-state BFS model checker coupled directly to real SQLAlchemy DB state.

Key properties:
- Every transition executes the real production Python service against an isolated
  in-memory SQLite database (with CheckConstraint, UniqueConstraint, and transactions).
- In-memory SQLite snapshots (`sqlite3.Connection.backup`) allow O(us) branching across
  all reachable interleavings without losing real-code fidelity.
- BFS guarantees that any reported invariant violation includes the shortest
  reproducible action trace in plain domain terms.
- Abstract state transitions are recorded so Mermaid `stateDiagram-v2` charts can be
  emitted directly from the explored graph.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import sqlite3
from typing import Any, Callable

from app import create_app
from app.core.constants import DataScope
from app.core.context import RequestContext
from app.core.exceptions import AppError
from app.extensions import db
from app.models.auth import UserAccount
from app.models.org import Employee
from app.services.auth_service import AuthService


@dataclass
class Counterexample:
    """Shortest reproducible trace violating a formal invariant."""

    invariant_id: str
    summary: str
    harm: str
    detail: str
    steps: list[str]
    final_state: str

    def format_text(self) -> str:
        lines = [
            f"[{self.invariant_id}] {self.summary}",
            f"  业务风险: {self.harm}",
            f"  违背详情: {self.detail}",
            "  最短反例路径:",
        ]
        if not self.steps:
            lines.append("    (初始状态即违背)")
        else:
            for idx, step in enumerate(self.steps, start=1):
                lines.append(f"    {idx}. {step}")
        lines.append(f"  终态快照: {self.final_state}")
        return "\n".join(lines)


@dataclass
class SuiteReport:
    """Structured output of one formal verification suite."""

    name: str
    domain: str
    method: str
    bounds: str
    assumptions: list[str]
    covered_code: list[str]
    invariants: list[str]
    states_explored: int = 0
    transitions_checked: int = 0
    inputs_checked: int = 0
    max_depth_reached: int = 0
    violations: list[Counterexample] = field(default_factory=list)
    mermaid_chart: str = ""

    @property
    def passed(self) -> bool:
        return len(self.violations) == 0

    def format_text(self) -> str:
        status = "PASS" if self.passed else f"FAIL ({len(self.violations)} violation(s))"
        lines = [
            f"=== {self.name} [{status}] ===",
            f"  领域: {self.domain}",
            f"  方法: {self.method}",
            f"  范围界限: {self.bounds}",
            f"  探索统计: states={self.states_explored}, transitions={self.transitions_checked}, "
            f"inputs={self.inputs_checked}, max_depth={self.max_depth_reached}",
            f"  不变量数: {len(self.invariants)} ({', '.join(self.invariants)})",
        ]
        if self.violations:
            lines.append("  发现的反例:")
            for ce in self.violations:
                for sub in ce.format_text().splitlines():
                    lines.append(f"    {sub}")
        return "\n".join(lines)


class SQLiteSnapshotStore:
    """Fast in-memory SQLite snapshot & restore helper over Flask-SQLAlchemy StaticPool."""

    def __init__(self) -> None:
        self._snapshots: list[sqlite3.Connection] = []

    @staticmethod
    def _live_conn() -> tuple[Any, sqlite3.Connection]:
        raw = db.engine.raw_connection()
        drv = getattr(raw, "driver_connection", None) or getattr(raw, "connection", raw)
        if not isinstance(drv, sqlite3.Connection):
            raw.close()
            raise RuntimeError(f"Expected sqlite3.Connection, got {type(drv)!r}")
        return raw, drv

    def take(self) -> sqlite3.Connection:
        db.session.expire_all()
        db.session.rollback()
        db.session.remove()
        raw, drv = self._live_conn()
        try:
            snap = sqlite3.connect(":memory:")
            drv.backup(snap)
            self._snapshots.append(snap)
            return snap
        finally:
            raw.close()

    def restore(self, snap: sqlite3.Connection) -> None:
        db.session.rollback()
        db.session.remove()
        raw, drv = self._live_conn()
        try:
            snap.backup(drv)
        finally:
            raw.close()
        db.session.remove()

    def close(self) -> None:
        for snap in self._snapshots:
            try:
                snap.close()
            except Exception:
                pass
        self._snapshots.clear()


def create_verification_app():
    """Create an isolated in-memory Flask testing app with super-admin RequestContext."""
    application = create_app("testing")
    return application


def seed_admin_context() -> RequestContext:
    """Initialize schema and return a COMPANY super-admin RequestContext."""
    db.create_all()
    AuthService.ensure_builtin_permissions(commit=True)
    AuthService.seed_preset_roles(commit=True)

    employee = Employee(name="形式化验证管理员", status=1)
    db.session.add(employee)
    db.session.flush()

    admin = UserAccount(
        username="fv_admin",
        employee_id=employee.id,
        is_super_admin=1,
        data_scope=DataScope.COMPANY.value,
        status=1,
        token_version=1,
    )
    admin.set_password("Password123!")
    db.session.add(admin)
    db.session.commit()

    return RequestContext(
        user_id=admin.id,
        employee_id=employee.id,
        username=admin.username,
        data_scope=DataScope.COMPANY.value,
        is_super_admin=True,
        permissions=set(),
        shop_ids=[],
    )


@dataclass
class ActionSpec:
    """One concrete candidate transition from a state."""

    label: str
    execute: Callable[[int], Any]
    allow_domain_error: bool = True
    check_post_exec: Callable[[Any, bool, Exception | None], list[tuple[str, str, str, str]]] | None = None


def build_mermaid_statechart(
    title: str,
    edges: set[tuple[str, str, str]],
    initial_label: str,
    max_edges: int = 32,
) -> str:
    """Render a compact Mermaid stateDiagram-v2 from explored abstract state transitions."""
    if not edges:
        return ""
    nodes: dict[str, str] = {}

    def _nid(label: str) -> str:
        if label not in nodes:
            nodes[label] = f"S{len(nodes)}"
        return nodes[label]

    lines = ["stateDiagram-v2", f"    %% {title}"]
    init_id = _nid(initial_label)
    sorted_edges = sorted(edges)
    shown = sorted_edges[:max_edges]
    for src, act, dst in shown:
        _nid(src)
        _nid(dst)
    for label, nid in nodes.items():
        safe_label = label.replace('"', "'")
        lines.append(f'    state "{safe_label}" as {nid}')
    lines.append(f"    [*] --> {init_id}")
    for src, act, dst in shown:
        safe_act = act.replace(":", " /")
        lines.append(f"    {_nid(src)} --> {_nid(dst)}: {safe_act}")
    if len(sorted_edges) > max_edges:
        lines.append(f"    %% ({len(sorted_edges) - max_edges} more abstract edges omitted)")
    return "\n".join(lines)


def run_bfs_model_check(
    *,
    report: SuiteReport,
    initial_fingerprint: Callable[[], Any],
    abstract_label: Callable[[], str],
    check_invariants: Callable[[], list[tuple[str, str, str, str]]],
    enumerate_actions: Callable[[int], list[ActionSpec]],
    rollback_snapshot_fn: Callable[[], Any] | None = None,
    max_depth: int = 4,
    max_states: int = 400,
    chart_title: str = "",
) -> SuiteReport:
    """Exhaustive bounded BFS over real-code transitions with shortest-counterexample reporting.

    `check_invariants()` returns a list of violations as tuples:
        `(invariant_id, summary, harm, detail)`.
    Only the FIRST (hence guaranteed shortest) counterexample per `invariant_id` is recorded.
    """
    store = SQLiteSnapshotStore()
    seen_violation_ids: set[str] = set()
    abstract_edges: set[tuple[str, str, str]] = set()
    step_counter = 0

    def _record_violation(inv_id: str, summary: str, harm: str, detail: str, trace: list[str]) -> None:
        if inv_id in seen_violation_ids:
            return
        seen_violation_ids.add(inv_id)
        report.violations.append(
            Counterexample(
                invariant_id=inv_id,
                summary=summary,
                harm=harm,
                detail=detail,
                steps=list(trace),
                final_state=abstract_label(),
            )
        )

    try:
        # Verify initial state
        init_fp = initial_fingerprint()
        init_label = abstract_label()
        for inv_id, summary, harm, detail in check_invariants():
            _record_violation(inv_id, summary, harm, detail, [])

        init_snap = store.take()
        visited: set[Any] = {init_fp}
        queue: deque[tuple[sqlite3.Connection, int, list[str], str]] = deque(
            [(init_snap, 0, [], init_label)]
        )
        report.states_explored = 1

        while queue:
            snap, depth, trace, src_label = queue.popleft()
            if depth > report.max_depth_reached:
                report.max_depth_reached = depth
            if depth >= max_depth:
                continue

            store.restore(snap)
            actions = enumerate_actions(depth)
            for action in actions:
                step_counter += 1
                store.restore(snap)
                pre_rb = rollback_snapshot_fn() if rollback_snapshot_fn else None

                succeeded = False
                result = None
                caught_exc: Exception | None = None
                try:
                    result = action.execute(step_counter)
                    succeeded = True
                except AppError as exc:
                    db.session.rollback()
                    caught_exc = exc
                    if not action.allow_domain_error:
                        _record_violation(
                            "UNEXPECTED_DOMAIN_ERROR",
                            f"合法前置操作抛出了意外业务异常: {action.label}",
                            "正常业务流程被错误拦截，导致单据无法流转。",
                            f"{type(exc).__name__}: {exc}",
                            trace + [action.label],
                        )
                except Exception as exc:
                    db.session.rollback()
                    caught_exc = exc
                    _record_violation(
                        "UNHANDLED_EXCEPTION",
                        f"执行操作时出现未捕获异常或数据库约束崩溃: {action.label}",
                        "服务层未正确拦截非法状态或违反了数据库约束，可能导致 500 故障或脏写。",
                        f"{type(exc).__name__}: {exc}",
                        trace + [action.label],
                    )

                report.transitions_checked += 1
                step_trace = trace + [action.label]

                # Check rollback atomicity when a domain error was raised
                if not succeeded and rollback_snapshot_fn is not None:
                    post_rb = rollback_snapshot_fn()
                    if post_rb != pre_rb:
                        _record_violation(
                            "ROLLBACK_ATOMICITY",
                            f"操作失败后发生部分脏写，未完全回滚: {action.label}",
                            "失败请求残留半写库存/财务数据，导致账实不符或状态撕裂。",
                            f"异常={type(caught_exc).__name__}({caught_exc}); "
                            f"回滚前={pre_rb} != 回滚后={post_rb}",
                            step_trace,
                        )

                # Action-specific post-condition check (e.g., idempotency, illegal transition rejection)
                if action.check_post_exec is not None:
                    for inv_id, summary, harm, detail in action.check_post_exec(
                        result, succeeded, caught_exc
                    ):
                        _record_violation(inv_id, summary, harm, detail, step_trace)

                if not succeeded:
                    continue

                # Global state invariants on every reachable post-transition state
                for inv_id, summary, harm, detail in check_invariants():
                    _record_violation(inv_id, summary, harm, detail, step_trace)

                dst_label = abstract_label()
                if dst_label != src_label:
                    abstract_edges.add((src_label, action.label, dst_label))

                fp = initial_fingerprint()
                if fp not in visited and len(visited) < max_states:
                    visited.add(fp)
                    report.states_explored += 1
                    next_snap = store.take()
                    queue.append((next_snap, depth + 1, step_trace, dst_label))

        if chart_title and abstract_edges:
            report.mermaid_chart = build_mermaid_statechart(
                title=chart_title,
                edges=abstract_edges,
                initial_label=init_label,
            )
    finally:
        store.close()

    return report
