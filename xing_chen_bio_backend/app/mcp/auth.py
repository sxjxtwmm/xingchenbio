"""Fail-closed identity resolution for ERP MCP transports (Streamable HTTP & stdio)."""

from __future__ import annotations

import os
import uuid

from flask import g
from flask_jwt_extended import decode_token
from sqlalchemy import select

from app.core.constants import DELETED_AT_ZERO
from app.core.context import RequestContext, populate_context_from_claims
from app.core.exceptions import AuthError
from app.extensions import db
from app.models.auth import UserAccount
from app.services.auth_service import AuthService


def _ensure_trace_id() -> str:
    trace_id = getattr(g, "trace_id", "")
    if not trace_id:
        trace_id = f"mcp-{uuid.uuid4().hex[:16]}"
        g.trace_id = trace_id
    return trace_id


def resolve_context_from_jwt_string(token: str) -> RequestContext:
    """Verify a raw Bearer access JWT and load live RBAC claims & session status."""
    raw = (token or "").strip()
    if raw.lower().startswith("bearer "):
        raw = raw[7:].strip()
    if not raw:
        raise AuthError("缺少有效 JWT 令牌")

    try:
        decoded = decode_token(raw)
    except Exception as exc:
        raise AuthError(f"无效或已过期的 JWT 令牌: {exc}") from exc

    if decoded.get("type") not in (None, "access"):
        raise AuthError("MCP 仅接受 access_token，禁止使用 refresh_token")

    identity = decoded.get("sub")
    if identity is None:
        raise AuthError("令牌缺少用户标识")

    _ensure_trace_id()
    live_claims = AuthService.verify_active_session(
        user_id=int(identity),
        token_version=decoded.get("token_version"),
    )
    return populate_context_from_claims(live_claims, int(identity))


def resolve_context_from_username(username: str) -> RequestContext:
    """Resolve an active local operator account by username for trusted stdio sessions."""
    clean = (username or "").strip()
    if not clean:
        raise AuthError("ERP_MCP_USERNAME 不能为空")

    user = db.session.scalars(
        select(UserAccount).where(
            UserAccount.username == clean,
            UserAccount.status == 1,
            UserAccount.deleted_at == DELETED_AT_ZERO,
        )
    ).first()
    if user is None:
        raise AuthError(f"MCP 本地账号「{clean}」不存在或已停用")

    _ensure_trace_id()
    live_claims = AuthService.verify_active_session(
        user_id=user.id,
        token_version=int(user.token_version or 1),
    )
    return populate_context_from_claims(live_claims, user.id)


def resolve_stdio_context() -> RequestContext:
    """Resolve stdio operator context from env vars; fail closed if unconfigured."""
    jwt_token = os.getenv("ERP_MCP_JWT", "").strip()
    if jwt_token:
        return resolve_context_from_jwt_string(jwt_token)

    username = os.getenv("ERP_MCP_USERNAME", "").strip()
    if username:
        return resolve_context_from_username(username)

    raise AuthError(
        "MCP stdio 未配置身份凭证：请设置环境变量 ERP_MCP_JWT（推荐）或 ERP_MCP_USERNAME；"
        "默认拒绝匿名或超管兜底访问。"
    )
