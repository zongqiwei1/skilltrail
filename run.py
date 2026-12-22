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
import time
import webbrowser

from skilltrail import bridge, live, windows, compare, semantic, reconcile
from skilltrail.store import Store

WEB = Path(__file__).resolve().parent / "web"
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.RLock()
ALLOWED = {"index.html", "app.js", "insights.js", "style.css", "icons.svg", "mark.svg"}


def prepare_pair(store, trial, d):
    args = d["preview"]
    if not store.demo and trial.all:
        with trial.lock:
            trial.sync()
            entry = trial.catalog.get(args["target"])
            if not entry or str(entry.path) != store.getskill(args["target"])["path"]:
                raise ValueError("目标已不在可管理范围")
    return store.pair(d)


def run_pair(server, demo, d):
    home = server.home
    store = Store(home / ("demo" if demo else "local"), demo)
    with closing(store.db), store.db:
        with LOCK:
            pair = prepare_pair(store, server.trial, d)
        if d.get("cmd") == "neighbors":
            (home / "private").mkdir(exist_ok=True, mode=0o700)
            return dict(
                matches=reconcile.neighbors(
                    home, pair["versions"][0], pair["test"]["rule"]
                )
            )
        result = compare.evaluate(
            home, pair, d["task"], d.get("guard", ""), d.get("exclude", "")
        )
        with LOCK:
            if prepare_pair(store, server.trial, d) != pair:
                raise ValueError("文件或规则已变化，结果已丢弃，请重新预览")
            store.db.execute(
                "INSERT INTO trials(proposal,version,verdict,regressions,created) VALUES(?,?,?,?,?)",
                (
                    d["preview"]["id"],
                    d["token"],
                    result["verdict"],
                    result["regressions"],
                    int(time.time()),
                ),
            )
        return result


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
        self.send_header("X-SkillTrail-Revision", "paired-1")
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
            if d["cmd"] in ("pair", "neighbors"):
                return self.respond(run_pair(self.server, demo, d))
            if d["cmd"] == "finals" and not demo:
                return self.respond(self.server.trial.auto_checks(d["enabled"]))
            if d["cmd"] == "thread" and not demo:
                return self.respond(
                    self.server.trial.control(d["active"], d.get("scope"))
                )
            if d["cmd"] == "model" and not demo and self.server.trial.config:
                store = Store(home / "local")
                with closing(store.db):
                    p = store.item(d["id"])
                try:
                    trial = self.server.trial
                    answer = live.evaluate(home, p["quote"], general=trial.all)
                except Exception:
                    raise ValueError("本地模型暂时不可用")
                return self.respond(
                    dict(
                        reusable=answer["decision"] == "keep",
                        target=p["target"],
                        rule=p["rule"],
                        reason="本次只复核反馈的复用价值。目标沿用首次匹配结果。",
                    )
                )
            with LOCK:
                store = Store(home / d["workspace"], demo)
                with closing(store.db), store.db:
                    if d["cmd"] == "state":
                        result = store.state()
                        result["qwen"] = self.server.trial.has_model()
                        result["retrieval"] = semantic.available(home)
                        if not demo:
                            result["live"] = self.server.trial.state()
                            result["offline"] = self.server.trial.ready()
                    elif d["cmd"] in ("discover", "connect", "disconnect"):
                        if d["cmd"] == "connect" and self.server.trial.all:
                            raise ValueError("全窗口模式下请勿重复接入项目")
                        result = bridge.connect(store, home, self.server.codex, d)
                    elif (
                        d["cmd"] == "change"
                        and d.get("op") == "accept"
                        and not demo
                        and self.server.trial.all
                    ):
                        trial = self.server.trial
                        with trial.lock:
                            trial.sync()
                            target = d["target"]
                            entry = trial.catalog.get(target)
                            if (
                                not entry
                                or str(entry.path) != store.getskill(target)["path"]
                            ):
                                raise ValueError("目标已不在可管理范围，请重新选择")
                            result = store.action(d)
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
    app.trial = windows.Desktop(home, app.codex, app.local)
    url = "http://" + app.local + ("/?workspace=local" if app.trial.config else "")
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
