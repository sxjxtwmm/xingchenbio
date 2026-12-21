"""Request context helpers for the single-tenant application."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from flask import g

from app.core.constants import DataScope


@dataclass
class RequestContext:
    """Authenticated operator context stored per request."""

    trace_id: str = ""
    user_id: int | None = None
    employee_id: int | None = None
    username: str = ""
    roles: list[str] = field(default_factory=list)
    permissions: set[str] = field(default_factory=set)
    data_scope: str = DataScope.SELF.value
    shop_ids: list[int] = field(default_factory=list)
    is_super_admin: bool = False

    def has_permission(self, perm: str) -> bool:
        if self.is_super_admin or "*" in self.permissions:
            return True
        return perm in self.permissions


def set_context(ctx: RequestContext) -> None:
    g.request_context = ctx


def get_context() -> RequestContext:
    ctx = getattr(g, "request_context", None)
    if ctx is None:
        ctx = RequestContext(trace_id=getattr(g, "trace_id", ""))
        g.request_context = ctx
    return ctx


def populate_context_from_claims(claims: dict[str, Any], identity: str | int) -> RequestContext:
    """Populate RequestContext from decoded JWT claims."""
    ctx = RequestContext(
        trace_id=getattr(g, "trace_id", ""),
        user_id=int(identity),
        employee_id=claims.get("employee_id"),
        username=claims.get("username", ""),
        roles=list(claims.get("roles", [])),
        permissions=set(claims.get("permissions", [])),
        data_scope=claims.get("data_scope", DataScope.SELF.value),
        shop_ids=list(claims.get("shop_ids", [])),
        is_super_admin=bool(claims.get("is_super_admin", False)),
    )
    set_context(ctx)
    return ctx


def get_employee_id() -> int | None:
    return get_context().employee_id


def get_trace_id() -> str:
    return getattr(g, "trace_id", "")
