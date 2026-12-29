"""CLI entrypoint for `python3 -m app.mcp` (stdio transport)."""

from __future__ import annotations

from app.mcp.stdio import main

if __name__ == "__main__":
    raise SystemExit(main())
