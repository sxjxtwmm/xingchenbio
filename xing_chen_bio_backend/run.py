"""Local development entry point."""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402

app = create_app(os.getenv("FLASK_ENV", "development"))

if __name__ == "__main__":
    # 默认仅监听本机，避免开发调试器（Werkzeug Debugger 可执行任意代码）暴露到局域网
    host = os.getenv("FLASK_HOST", "127.0.0.1")
    port = int(os.getenv("FLASK_PORT", "5000"))
    debug = app.config.get("DEBUG", False)
    if debug and host not in {"127.0.0.1", "localhost", "::1"}:
        print(f"[安全提示] 调试模式下监听 {host} 会将调试器暴露到网络，已强制关闭调试器")
        debug = False
    app.run(host=host, port=port, debug=debug)
