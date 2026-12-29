"""Local stdio MCP transport for Antigravity, Claude Desktop, Cursor, and CLI agents.

Usage:
    cd xing_chen_bio_backend
    ERP_MCP_JWT="<access_token>" python3 -m app.mcp
    # or for trusted local workstation access:
    ERP_MCP_USERNAME="admin" python3 -m app.mcp

Strict stdio protocol rule:
- ONLY newline-delimited JSON-RPC 2.0 messages are written to stdout.
- All logs and errors go strictly to stderr.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import sys
from typing import TextIO

from flask import Flask

from app.core.exceptions import AuthError
from app.extensions import db
from app.mcp import get_mcp_server
from app.mcp.auth import resolve_stdio_context


def _configure_stderr_logging() -> None:
    """Redirect every root/app logger handler to stderr so stdout stays 100% clean JSON-RPC."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    root.addHandler(stderr_handler)
    root.setLevel(logging.WARNING)


def _create_stdio_app() -> Flask:
    """Build Flask app for stdio MCP without emitting anything to stdout."""
    backend_root = Path(__file__).resolve().parents[2]
    os.chdir(backend_root)
    try:
        from dotenv import load_dotenv

        env_file = backend_root / ".env"
        if env_file.is_file():
            load_dotenv(env_file)
    except Exception:
        pass

    # Prevent file/stdout handler leaks in stdio mode
    os.environ["LOG_TO_FILE"] = "false"

    env_name = (os.getenv("FLASK_ENV") or "development").strip().lower()
    if env_name == "production":
        from app import create_app

        app = create_app("production")
    else:
        from app import create_local_app

        app = create_local_app()

    _configure_stderr_logging()
    return app


def serve_stdio(
    app: Flask,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the newline-delimited JSON-RPC 2.0 stdio loop against `app`."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    err_stream = stderr or sys.stderr

    # Fail-fast identity validation on startup so misconfigured clients see an immediate error
    with app.app_context():
        try:
            ctx = resolve_stdio_context()
            err_stream.write(
                f"[xingchenbio-erp-mcp] stdio ready as user={ctx.username} "
                f"scope={ctx.data_scope} roles={ctx.roles}\n"
            )
            err_stream.flush()
        except AuthError as exc:
            err_stream.write(f"[xingchenbio-erp-mcp] auth failed: {exc.message}\n")
            err_stream.flush()
            return 2
        finally:
            db.session.remove()

    server = get_mcp_server()
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue

        try:
            payload = json.loads(line)
        except Exception:
            err_obj = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error: invalid JSON line"},
            }
            out_stream.write(json.dumps(err_obj, ensure_ascii=False, separators=(",", ":")) + "\n")
            out_stream.flush()
            continue

        with app.app_context():
            try:
                # Re-verify live account/token_version/permissions on every message
                ctx = resolve_stdio_context()
                response_body, _, _ = server.handle_payload(payload, ctx)
            except AuthError as exc:
                req_id = payload.get("id") if isinstance(payload, dict) else None
                if isinstance(payload, dict) and "id" not in payload:
                    response_body = None
                else:
                    response_body = {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32001, "message": f"Authentication failed: {exc.message}"},
                    }
            finally:
                db.session.remove()

        if response_body is not None:
            out_stream.write(
                json.dumps(response_body, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            out_stream.flush()

    return 0


def main() -> int:
    _configure_stderr_logging()
    app = _create_stdio_app()
    return serve_stdio(app)


if __name__ == "__main__":
    raise SystemExit(main())
