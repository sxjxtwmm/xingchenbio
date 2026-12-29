"""Automatic OpenAPI 3.0.3 schema generator and interactive Swagger UI for Flask + Pydantic v2."""

from __future__ import annotations

import re
from typing import Any

from flask import Flask, Response, jsonify, redirect
from pydantic import BaseModel

TAG_LABELS: dict[str, str] = {
    "health": "Health 健康检查",
    "auth": "Auth 认证与RBAC权限",
    "org": "Org 组织店铺仓库员工字典",
    "partner": "Partner 客户供应商与报价",
    "product": "Product 原料商品SPU/SKU",
    "inventory": "Inventory 批次库存与效期",
    "purchase": "Purchase 采购与入库",
    "order": "Order 订单与财务收退刷",
    "fulfillment": "Fulfillment 发退货与打样",
    "report": "Report 经营看板与导出",
    "mcp": "MCP AI 工具协议接口",
}

_PATH_PARAM_RE = re.compile(r"<(?:(?P<converter>[^:>]+):)?(?P<name>[^>]+)>")


def _extract_attr(fn: Any, attr: str) -> Any:
    """Walk __wrapped__ chain to retrieve OpenAPI metadata attached by stacked decorators."""
    cur = fn
    visited: set[int] = set()
    while cur is not None and id(cur) not in visited:
        visited.add(id(cur))
        if hasattr(cur, attr):
            return getattr(cur, attr)
        cur = getattr(cur, "__wrapped__", None)
    return None


def _convert_rule_path(rule: str) -> tuple[str, list[dict[str, Any]]]:
    params: list[dict[str, Any]] = []

    def _replace(match: re.Match[str]) -> str:
        converter = match.group("converter") or "string"
        name = match.group("name")
        schema_type = "integer" if converter == "int" else "string"
        params.append(
            {
                "name": name,
                "in": "path",
                "required": True,
                "schema": {"type": schema_type},
            }
        )
        return "{" + name + "}"

    openapi_path = _PATH_PARAM_RE.sub(_replace, rule)
    return openapi_path, params


def _register_pydantic_schema(
    model_cls: type[BaseModel],
    components_schemas: dict[str, Any],
) -> dict[str, Any]:
    raw = model_cls.model_json_schema(ref_template="#/components/schemas/{model}")
    defs = raw.pop("$defs", {})
    for name, sub_schema in defs.items():
        components_schemas[name] = sub_schema
    schema_name = model_cls.__name__
    components_schemas[schema_name] = raw
    return {"$ref": f"#/components/schemas/{schema_name}"}


def _query_params_from_model(
    model_cls: type[BaseModel],
    components_schemas: dict[str, Any],
) -> list[dict[str, Any]]:
    raw = model_cls.model_json_schema(ref_template="#/components/schemas/{model}")
    defs = raw.pop("$defs", {})
    for name, sub_schema in defs.items():
        components_schemas[name] = sub_schema
    required_set = set(raw.get("required", []))
    params: list[dict[str, Any]] = []
    for prop_name, prop_schema in raw.get("properties", {}).items():
        params.append(
            {
                "name": prop_name,
                "in": "query",
                "required": prop_name in required_set,
                "schema": prop_schema,
            }
        )
    return params


def build_openapi_spec(app: Flask) -> dict[str, Any]:
    """Introspect registered /api/v1 Flask routes and emit an OpenAPI 3.0.3 document."""
    components_schemas: dict[str, Any] = {
        "ApiResponse": {
            "type": "object",
            "properties": {
                "code": {"type": "integer", "example": 0},
                "message": {"type": "string", "example": "ok"},
                "data": {"nullable": True},
                "trace_id": {"type": "string", "nullable": True},
            },
        }
    }
    paths: dict[str, dict[str, Any]] = {}
    used_tags: set[str] = set()

    for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        if not rule.rule.startswith("/api/v1") or rule.rule in {
            "/api/v1/openapi.json",
            "/api/v1/docs",
        }:
            continue

        view_fn = app.view_functions.get(rule.endpoint)
        if view_fn is None:
            continue

        openapi_path, path_params = _convert_rule_path(rule.rule)
        endpoint_parts = rule.endpoint.split(".")
        tag_key = endpoint_parts[1] if len(endpoint_parts) >= 3 else endpoint_parts[0]
        tag_label = TAG_LABELS.get(tag_key, tag_key)
        used_tags.add(tag_label)

        body_cls = _extract_attr(view_fn, "_openapi_body")
        query_cls = _extract_attr(view_fn, "_openapi_query")
        require_auth_flag = bool(_extract_attr(view_fn, "_openapi_auth"))
        perm_code = _extract_attr(view_fn, "_openapi_perm")

        doc = (view_fn.__doc__ or "").strip()
        summary = doc.splitlines()[0] if doc else view_fn.__name__.replace("_", " ").title()
        description_parts: list[str] = []
        if doc:
            description_parts.append(doc)
        if perm_code:
            description_parts.append(f"**需要权限**: `{perm_code}`")

        methods = sorted(m for m in (rule.methods or set()) if m not in {"HEAD", "OPTIONS"})
        path_item = paths.setdefault(openapi_path, {})

        for method in methods:
            parameters = list(path_params)
            if query_cls is not None:
                parameters.extend(_query_params_from_model(query_cls, components_schemas))

            operation: dict[str, Any] = {
                "tags": [tag_label],
                "summary": summary,
                "operationId": f"{method.lower()}_{rule.endpoint.replace('.', '_')}",
                "responses": {
                    "200": {
                        "description": "成功",
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/ApiResponse"}
                            }
                        },
                    },
                    "401": {"description": "未认证或令牌失效"},
                    "403": {"description": "无操作权限"},
                    "422": {"description": "请求参数校验失败"},
                },
            }
            if description_parts:
                operation["description"] = "\n\n".join(description_parts)
            if parameters:
                operation["parameters"] = parameters
            if body_cls is not None and method in {"POST", "PUT", "PATCH"}:
                ref = _register_pydantic_schema(body_cls, components_schemas)
                operation["requestBody"] = {
                    "required": True,
                    "content": {"application/json": {"schema": ref}},
                }
            if require_auth_flag:
                operation["security"] = [{"BearerAuth": []}]

            path_item[method.lower()] = operation

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "星尘生物 B2B ERP 后端 API",
            "version": "1.0.0",
            "description": (
                "基于 Flask 3 + SQLAlchemy 2 + Pydantic v2 构建的多租户原料贸易 ERP 接口文档。\n\n"
                "**快速调试步骤**：\n"
                "1. 首次部署调用 `POST /api/v1/auth/bootstrap` 初始化公司与管理员；\n"
                "2. 调用 `POST /api/v1/auth/login` 获取 `access_token`；\n"
                "3. 点击右上角 **Authorize**，填入 `access_token`（无需手写 Bearer 前缀）即可在线调试全部接口。"
            ),
        },
        "tags": [{"name": label} for label in TAG_LABELS.values() if label in used_tags],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                }
            },
            "schemas": components_schemas,
        },
    }


SWAGGER_UI_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>星尘生物 ERP · Swagger API 文档</title>
  <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css" />
  <style>
    body { margin: 0; background: #fafafa; }
    .topbar { display: none; }
  </style>
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
  <script>
    window.onload = function () {
      window.ui = SwaggerUIBundle({
        url: "/api/v1/openapi.json",
        dom_id: "#swagger-ui",
        deepLinking: true,
        persistAuthorization: true,
        docExpansion: "list",
        filter: true,
        presets: [SwaggerUIBundle.presets.apis]
      });
    };
  </script>
</body>
</html>
"""


def register_openapi(app: Flask) -> None:
    """Mount OpenAPI JSON spec and Swagger UI endpoints on the Flask application."""

    @app.get("/api/v1/openapi.json")
    def openapi_json():
        return jsonify(build_openapi_spec(app))

    @app.get("/api/v1/docs")
    def swagger_ui():
        return Response(SWAGGER_UI_HTML, mimetype="text/html; charset=utf-8")

    @app.get("/docs")
    def docs_redirect():
        return redirect("/api/v1/docs")
