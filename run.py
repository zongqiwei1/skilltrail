#!/usr/bin/env python3
"""SkillTrail · local review console and Codex hook entry point."""

import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import webbrowser

from skilltrail import bridge
from skilltrail.store import Store

WEB = Path(__file__).resolve().parent / "web"
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.RLock()
ALLOWED = {"index.html", "app.js", "style.css", "icons.svg", "mark.svg"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, body, code=200, mime="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
        )
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        return self.headers.get("Host") == self.server.local

    def do_GET(self):
        name = self.path.split("?")[0][1:] or "index.html"
        if not self.host_ok() or name not in ALLOWED:
            return self.respond({}, 404)
        data = (WEB / name).read_bytes()
        if name == "index.html":
            data = data.replace(b"__NONCE__", TOKEN.encode())
        self.respond(data, mime=mimetypes.guess_type(name)[0] or "text/plain")

    def do_POST(self):
        if (
            not self.host_ok()
            or self.path != "/api"
            or self.headers.get("X-Trail") != TOKEN
            or self.headers.get("Origin") != "http://" + self.server.local
        ):
            return self.respond({"error": "请重新打开本地应用"}, 403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 6 * 1024 * 1024:
                return self.respond({"error": "请求大小超出限制"}, 413)
            d = json.loads(self.rfile.read(size))
            demo = d["workspace"] == "demo"
            if d["workspace"] not in ("demo", "local"):
                raise ValueError("工作区无效")
            home = self.server.home
            with LOCK:
                store = Store(home / d["workspace"], demo)
                with closing(store.db), store.db:
                    if d["cmd"] == "state":
                        result = store.state()
                    elif d["cmd"] in ("discover", "connect", "disconnect"):
                        result = bridge.connect(store, home, self.server.codex, d)
                    else:
                        result = store.action(d)
            self.respond(result)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            sqlite3.Error,
        ) as e:
            self.respond(
                {
                    "error": str(e)
                    if isinstance(e, ValueError)
                    else "操作未完成，请检查输入、目录权限和数据库状态"
                },
                400,
            )


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description="SkillTrail · Local skill review")
    p.add_argument("--home", type=Path, default=Path.home() / ".skilltrail")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("mode", nargs="?", default="serve", choices=["serve", "hook"])
    args = p.parse_args()
    home = args.home.expanduser().resolve()
    if args.mode == "hook":
        # A broken extension must never block a user's conversation.
        result = {}
        try:
            if (home / "local" / "trail.sqlite").is_file():
                payload = json.loads(sys.stdin.buffer.read(2_000_000))
                store = Store(home / "local")
                with closing(store.db), store.db:
                    result = bridge.event(store, payload)
        except Exception:
            pass
        print(json.dumps(result, ensure_ascii=False))
        return
    try:
        app = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        sys.exit("端口被占用，请检查是否已打开 SkillTrail 或更换 --port")
    app.home = home
    app.codex = (
        Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
        .expanduser()
        .resolve()
    )
    app.local = f"127.0.0.1:{app.server_port}"
    url = "http://" + app.local
    print(f"SkillTrail  {url}\n按 Control+C 结束本地服务", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.server_close()


if __name__ == "__main__":
    main()
