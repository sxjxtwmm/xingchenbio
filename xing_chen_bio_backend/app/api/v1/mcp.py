"""MCP Streamable HTTP (2025-03-26) endpoint mounted at /api/v1/mcp."""

from __future__ import annotations

import json
from urllib.parse import urlparse

from flask import Blueprint, Response, current_app, request

from app.core.context import get_context
from app.core.decorators import require_auth
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.mcp import get_mcp_server
from app.mcp.protocol import DEFAULT_PROTOCOL_VERSION

bp = Blueprint("mcp", __name__, url_prefix="/mcp")


def _origin_base(raw_url: str) -> str:
    parsed = urlparse((raw_url or "").strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _assert_mcp_enabled_and_origin() -> None:
    if not bool(current_app.config.get("MCP_ENABLED", True)):
        raise NotFoundError("MCP 服务未启用")

    origin = (request.headers.get("Origin") or "").strip()
    if not origin:
        # Non-browser MCP clients (Antigravity, Cursor, Claude, curl, SDKs) omit Origin
        return

    req_origin = _origin_base(origin)
    host_origin = _origin_base(request.host_url)
    if req_origin and req_origin == host_origin:
        return

    allowed_raw = ",".join(
        part
        for part in (
            str(current_app.config.get("MCP_ALLOWED_ORIGINS", "") or ""),
            str(current_app.config.get("CORS_ORIGINS", "") or ""),
        )
        if part.strip()
    )
    allowed_items = [item.strip() for item in allowed_raw.split(",") if item.strip()]
    if "*" in allowed_items:
        return
    allowed_bases = {_origin_base(item) for item in allowed_items}
    if req_origin and req_origin in allowed_bases:
        return

    raise PermissionDeniedError("拒绝来自未授权 Origin 的 MCP 跨域请求")


def _json_response(body: object, *, status: int, protocol_version: str) -> Response:
    payload = json.dumps(body, ensure_ascii=False)
    resp = Response(payload, status=status, mimetype="application/json")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["MCP-Protocol-Version"] = protocol_version
    return resp


@bp.route("", methods=["POST", "GET", "DELETE"])
@require_auth
def mcp_streamable_http() -> Response:
    """Stateless MCP Streamable HTTP endpoint authenticated via live Bearer JWT."""
    _assert_mcp_enabled_and_origin()

    if request.method == "GET":
        resp = Response("", status=405)
        resp.headers["Allow"] = "POST, DELETE"
        resp.headers["MCP-Protocol-Version"] = DEFAULT_PROTOCOL_VERSION
        return resp

    if request.method == "DELETE":
        resp = Response("", status=204)
        resp.headers["MCP-Protocol-Version"] = DEFAULT_PROTOCOL_VERSION
        return resp

    raw_bytes = request.get_data(cache=False) or b""
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return _json_response(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error: invalid JSON payload"},
            },
            status=400,
            protocol_version=DEFAULT_PROTOCOL_VERSION,
        )

    server = get_mcp_server()
    response_body, status_code, protocol_version = server.handle_payload(
        payload, get_context()
    )
    if response_body is None:
        resp = Response("", status=status_code)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["MCP-Protocol-Version"] = protocol_version
        return resp
    return _json_response(
        response_body,
        status=status_code,
        protocol_version=protocol_version,
    )
