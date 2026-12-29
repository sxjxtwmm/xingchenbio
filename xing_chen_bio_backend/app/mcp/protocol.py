"""Zero-dependency MCP (2025-03-26 / 2024-11-05) JSON-RPC 2.0 protocol dispatcher."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
import json
import logging
from typing import Any

from pydantic import BaseModel, ValidationError as PydanticValidationError

from app.core.context import RequestContext, set_context
from app.core.exceptions import AppError
from app.extensions import db

logger = logging.getLogger(__name__)

SERVER_NAME = "xingchenbio-erp"
SERVER_VERSION = "1.0.0"
DEFAULT_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)

SERVER_INSTRUCTIONS = (
    "XingChenBio ERP MCP Server (controlled read + low-risk application write). "
    "All tools enforce the authenticated user's live RBAC permissions, data scope "
    "(SELF/SHOP/COMPANY), and supplier-source masking. High-risk warehouse stock "
    "execution (shipping, batch deduction, inbound, return storing, sample shipping) "
    "and financial mutations (payments, refunds, approvals, settlements) are blocked "
    "in MCP and must be executed by authorized staff inside the ERP UI."
)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, (set, frozenset)):
        return sorted(obj)
    return str(obj)


def _dumps_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=_json_default)


def _jsonrpc_ok(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any, code: int, message: str, data: Any | None = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


@dataclass(frozen=True)
class ToolDef:
    """Registered MCP tool specification with RBAC guard and Pydantic schema."""

    name: str
    title: str
    description: str
    input_schema: type[BaseModel]
    handler: Callable[[Any, RequestContext], Any]
    required_perms: tuple[str, ...] = ()
    read_only: bool = True
    destructive: bool = False
    idempotent: bool = True

    def is_allowed(self, ctx: RequestContext) -> bool:
        if not self.required_perms:
            return True
        if ctx.is_super_admin:
            return True
        return any(ctx.has_permission(p) for p in self.required_perms)

    def to_mcp_descriptor(self) -> dict[str, Any]:
        schema = self.input_schema.model_json_schema()
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": schema,
            "annotations": {
                "title": self.title,
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": self.idempotent,
                "openWorldHint": False,
            },
        }


@dataclass(frozen=True)
class ResourceDef:
    """Registered read-only MCP resource."""

    uri: str
    name: str
    description: str
    mime_type: str
    reader: Callable[[RequestContext], Any]

    def to_mcp_descriptor(self) -> dict[str, Any]:
        return {
            "uri": self.uri,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }


@dataclass(frozen=True)
class PromptArgDef:
    name: str
    description: str
    required: bool = False


@dataclass(frozen=True)
class PromptDef:
    """Registered MCP prompt template."""

    name: str
    description: str
    arguments: tuple[PromptArgDef, ...] = field(default_factory=tuple)
    builder: Callable[[dict[str, str]], list[dict[str, Any]]] = field(
        default=lambda _args: []
    )

    def to_mcp_descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "arguments": [
                {
                    "name": a.name,
                    "description": a.description,
                    "required": a.required,
                }
                for a in self.arguments
            ],
        }


class McpServer:
    """Stateless JSON-RPC 2.0 MCP server shared by Streamable HTTP and stdio."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDef] = {}
        self._resources: dict[str, ResourceDef] = {}
        self._prompts: dict[str, PromptDef] = {}

    def register_tool(self, tool: ToolDef) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Duplicate MCP tool name: {tool.name}")
        self._tools[tool.name] = tool

    def register_resource(self, resource: ResourceDef) -> None:
        if resource.uri in self._resources:
            raise ValueError(f"Duplicate MCP resource URI: {resource.uri}")
        self._resources[resource.uri] = resource

    def register_prompt(self, prompt: PromptDef) -> None:
        if prompt.name in self._prompts:
            raise ValueError(f"Duplicate MCP prompt name: {prompt.name}")
        self._prompts[prompt.name] = prompt

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(self._tools.keys())

    def handle_payload(
        self, payload: Any, ctx: RequestContext
    ) -> tuple[Any | None, int, str]:
        """Dispatch a parsed JSON-RPC object or batch array.

        Returns `(response_body_or_None, http_status, negotiated_protocol_version)`.
        """
        set_context(ctx)

        if isinstance(payload, list):
            if not payload:
                return (
                    _jsonrpc_error(None, -32600, "Invalid Request: empty batch"),
                    400,
                    DEFAULT_PROTOCOL_VERSION,
                )
            responses: list[dict[str, Any]] = []
            proto = DEFAULT_PROTOCOL_VERSION
            for item in payload:
                resp, _, item_proto = self._handle_single(item, ctx)
                if item_proto:
                    proto = item_proto
                if resp is not None:
                    responses.append(resp)
            if not responses:
                return None, 202, proto
            return responses, 200, proto

        if not isinstance(payload, dict):
            return (
                _jsonrpc_error(None, -32600, "Invalid Request: expected JSON object"),
                400,
                DEFAULT_PROTOCOL_VERSION,
            )

        return self._handle_single(payload, ctx)

    def _handle_single(
        self, msg: Any, ctx: RequestContext
    ) -> tuple[dict[str, Any] | None, int, str]:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return (
                _jsonrpc_error(
                    msg.get("id") if isinstance(msg, dict) else None,
                    -32600,
                    "Invalid Request: jsonrpc must be '2.0'",
                ),
                400,
                DEFAULT_PROTOCOL_VERSION,
            )

        method = msg.get("method")
        if not isinstance(method, str) or not method:
            return (
                _jsonrpc_error(msg.get("id"), -32600, "Invalid Request: missing method"),
                400,
                DEFAULT_PROTOCOL_VERSION,
            )

        is_notification = "id" not in msg
        req_id = msg.get("id")
        params = msg.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            if is_notification:
                return None, 202, DEFAULT_PROTOCOL_VERSION
            return (
                _jsonrpc_error(req_id, -32602, "Invalid params: expected object"),
                200,
                DEFAULT_PROTOCOL_VERSION,
            )

        # JSON-RPC notifications produce no response body
        if is_notification:
            return None, 202, DEFAULT_PROTOCOL_VERSION

        if method == "initialize":
            requested = str(params.get("protocolVersion") or "").strip()
            negotiated = (
                requested
                if requested in SUPPORTED_PROTOCOL_VERSIONS
                else DEFAULT_PROTOCOL_VERSION
            )
            return (
                _jsonrpc_ok(
                    req_id,
                    {
                        "protocolVersion": negotiated,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                            "prompts": {"listChanged": False},
                        },
                        "serverInfo": {
                            "name": SERVER_NAME,
                            "version": SERVER_VERSION,
                        },
                        "instructions": SERVER_INSTRUCTIONS,
                    },
                ),
                200,
                negotiated,
            )

        if method == "ping":
            return _jsonrpc_ok(req_id, {}), 200, DEFAULT_PROTOCOL_VERSION

        if method == "tools/list":
            visible_tools = [
                t.to_mcp_descriptor()
                for t in self._tools.values()
                if t.is_allowed(ctx)
            ]
            return _jsonrpc_ok(req_id, {"tools": visible_tools}), 200, DEFAULT_PROTOCOL_VERSION

        if method == "tools/call":
            return self._handle_tool_call(req_id, params, ctx), 200, DEFAULT_PROTOCOL_VERSION

        if method == "resources/list":
            resources = [r.to_mcp_descriptor() for r in self._resources.values()]
            return _jsonrpc_ok(req_id, {"resources": resources}), 200, DEFAULT_PROTOCOL_VERSION

        if method == "resources/read":
            return self._handle_resource_read(req_id, params, ctx), 200, DEFAULT_PROTOCOL_VERSION

        if method == "prompts/list":
            prompts = [p.to_mcp_descriptor() for p in self._prompts.values()]
            return _jsonrpc_ok(req_id, {"prompts": prompts}), 200, DEFAULT_PROTOCOL_VERSION

        if method == "prompts/get":
            return self._handle_prompt_get(req_id, params), 200, DEFAULT_PROTOCOL_VERSION

        return (
            _jsonrpc_error(req_id, -32601, f"Method not found: {method}"),
            200,
            DEFAULT_PROTOCOL_VERSION,
        )

    def _handle_tool_call(
        self, req_id: Any, params: dict[str, Any], ctx: RequestContext
    ) -> dict[str, Any]:
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name:
            return _jsonrpc_error(req_id, -32602, "Invalid params: missing tool name")

        tool = self._tools.get(tool_name)
        if tool is None:
            return _jsonrpc_error(req_id, -32601, f"Unknown tool: {tool_name}")

        if not tool.is_allowed(ctx):
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": _dumps_json(
                                {
                                    "error": "PERMISSION_DENIED",
                                    "code": 40300,
                                    "message": f"当前账号缺少执行工具「{tool_name}」所需权限: {' / '.join(tool.required_perms)}",
                                }
                            ),
                        }
                    ],
                    "isError": True,
                },
            )

        raw_args = params.get("arguments")
        if raw_args is None:
            raw_args = {}
        elif not isinstance(raw_args, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid params: arguments must be an object")

        try:
            parsed_args = tool.input_schema.model_validate(raw_args)
        except PydanticValidationError as exc:
            details = [
                {
                    "field": ".".join(str(p) for p in err.get("loc", ())),
                    "message": err.get("msg", "参数校验失败"),
                }
                for err in exc.errors()
            ]
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": _dumps_json(
                                {
                                    "error": "VALIDATION_ERROR",
                                    "code": 42200,
                                    "message": "工具参数校验失败",
                                    "details": details,
                                }
                            ),
                        }
                    ],
                    "isError": True,
                },
            )

        try:
            set_context(ctx)
            result = tool.handler(parsed_args, ctx)
            if not tool.read_only:
                logger.info(
                    "MCP write tool executed: tool=%s user=%s employee_id=%s trace_id=%s",
                    tool.name,
                    ctx.username,
                    ctx.employee_id,
                    ctx.trace_id,
                )
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [{"type": "text", "text": _dumps_json(result)}],
                    "isError": False,
                },
            )
        except AppError as exc:
            db.session.rollback()
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": _dumps_json(
                                {
                                    "error": type(exc).__name__,
                                    "code": exc.code,
                                    "message": exc.message,
                                    "details": exc.details,
                                }
                            ),
                        }
                    ],
                    "isError": True,
                },
            )
        except Exception:
            db.session.rollback()
            logger.exception("Unhandled error in MCP tool=%s", tool.name)
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [
                        {
                            "type": "text",
                            "text": _dumps_json(
                                {
                                    "error": "INTERNAL_ERROR",
                                    "code": 50000,
                                    "message": "服务器内部错误，请查看服务端日志",
                                }
                            ),
                        }
                    ],
                    "isError": True,
                },
            )

    def _handle_resource_read(
        self, req_id: Any, params: dict[str, Any], ctx: RequestContext
    ) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            return _jsonrpc_error(req_id, -32602, "Invalid params: missing resource uri")
        res = self._resources.get(uri)
        if res is None:
            return _jsonrpc_error(req_id, -32002, f"Resource not found: {uri}")
        try:
            set_context(ctx)
            data = res.reader(ctx)
            text = data if isinstance(data, str) else _dumps_json(data)
            return _jsonrpc_ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": res.uri,
                            "mimeType": res.mime_type,
                            "text": text,
                        }
                    ]
                },
            )
        except Exception:
            db.session.rollback()
            logger.exception("Unhandled error reading MCP resource=%s", uri)
            return _jsonrpc_error(req_id, -32603, f"Failed to read resource: {uri}")

    def _handle_prompt_get(
        self, req_id: Any, params: dict[str, Any]
    ) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return _jsonrpc_error(req_id, -32602, "Invalid params: missing prompt name")
        prompt = self._prompts.get(name)
        if prompt is None:
            return _jsonrpc_error(req_id, -32602, f"Unknown prompt: {name}")
        raw_args = params.get("arguments") or {}
        if not isinstance(raw_args, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid params: arguments must be an object")
        str_args = {str(k): str(v) for k, v in raw_args.items() if v is not None}
        for arg_def in prompt.arguments:
            if arg_def.required and not str_args.get(arg_def.name):
                return _jsonrpc_error(
                    req_id, -32602, f"Missing required prompt argument: {arg_def.name}"
                )
        return _jsonrpc_ok(
            req_id,
            {
                "description": prompt.description,
                "messages": prompt.builder(str_args),
            },
        )
