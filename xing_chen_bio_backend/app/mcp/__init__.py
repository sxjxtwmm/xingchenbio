"""XingChenBio ERP Model Context Protocol (MCP) server package.

Provides controlled read + low-risk application-write ERP tools over both:
- Streamable HTTP (`POST /api/v1/mcp`, authenticated via Bearer JWT)
- Local stdio (`python3 -m app.mcp`, authenticated via `ERP_MCP_JWT` or `ERP_MCP_USERNAME`)
"""

from __future__ import annotations

from app.mcp.protocol import McpServer

__all__ = ["McpServer", "get_mcp_server"]


_server_singleton: McpServer | None = None


def get_mcp_server() -> McpServer:
    """Return the lazily initialized singleton ERP MCP server."""
    global _server_singleton
    if _server_singleton is None:
        from app.mcp.tools import build_erp_mcp_server

        _server_singleton = build_erp_mcp_server()
    return _server_singleton
