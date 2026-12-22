"""Opt-in, append-only observation of local Codex sessions. Never replays a backlog."""

from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from . import live, routing, versions
from .store import Store


def records(stream, since, catalog):
    """Ignore tool results, model messages and partial lines. Retain only skill IDs from calls."""
    while True:
        pos = stream.tell()
        data = stream.readline(128 * 1024)
        if not data:
            break
        large = False
        while len(data) == 128 * 1024 and not data.endswith(b"\n"):
            large = True
            data = stream.readline(128 * 1024)
        if not data.endswith(b"\n"):
            stream.seek(pos)
            return
        if large or b'"response_item"' not in data[:240]:
            continue
        try:
            row = json.loads(data)
            if (
                row.get("timestamp")
                and datetime.fromisoformat(
                    row["timestamp"].replace("Z", "+00:00")
                ).timestamp()
                < since
            ):
                continue
            p = row["payload"]
            if p.get("type") == "function_call" and p.get("name") in {
                "exec_command",
                "functions.exec",
                "shell_command",
                "shell",
                "read_file",
                "functions.shell_command",
                "functions.exec_command",
            }:
                args = p.get("arguments", "")
                if isinstance(args, str) and "SKILL.md" in args and len(args) < 5000:
                    used = {n for n, e in catalog.items() if "/" + e.location in args}
                    if used:
                        yield used
            elif p.get("type") == "custom_tool_call" and p.get("name") in {
                "exec",
                "functions.exec",
            }:
                args = p.get("input", "")
                if isinstance(args, str) and len(args) < 5000:
                    used = {n for n, e in catalog.items() if "/" + e.location in args}
                    if used:
                        yield used
            elif p.get("role") == "user":
                text = live.message(row)
                if text:
                    yield text
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OverflowError,
            RecursionError,
        ):
            continue


class Tail:
    def __init__(self, root):
        self.root = root
        self.since = time.time()
        self.offsets = {}
        self.recent = {}
        for path, st in self.files():
            self.offsets[path] = (st.st_ino, st.st_size)

    def files(self):
        if not self.root.is_dir() or self.root.resolve() != self.root:
            raise OSError("会话目录不可用")
        for path in self.root.glob("*/*/*/*.jsonl"):
            try:
                st = path.lstat()
                if (
                    path.is_file()
                    and not path.is_symlink()
                    and (path in self.offsets or path.resolve() == path)
                ):
                    yield path, st
            except (OSError, RuntimeError):
                continue

    def scan(self, catalog):
        for path, st in self.files():
            ino, pos = self.offsets.get(path, (st.st_ino, 0))
            if ino != st.st_ino or st.st_size < pos:
                self.recent.pop(path, None)
                self.offsets[path] = (st.st_ino, st.st_size)
                continue
            if st.st_size == pos:
                continue
            try:
                if path.resolve() != path:
                    continue
                with open(
                    path,
                    "rb",
                    opener=lambda f, flags: os.open(f, flags | os.O_NOFOLLOW),
                ) as stream:
                    if os.fstat(stream.fileno()).st_ino != ino:
                        continue
                    stream.seek(pos)
                    for item in records(stream, self.since, catalog):
                        self.offsets[path] = (ino, stream.tell())
                        names, stamp = self.recent.get(path, (set(), 0))
                        now = time.monotonic()
                        if now - stamp > 1800:
                            names = set()
                        if isinstance(item, set):
                            self.recent[path] = (names | item, now)
                            continue
                        explicit = (
                            routing.mentions(item, catalog)
                            if len(item) < 2000
                            else set()
                        )
                        clean = routing.candidate(item)
                        self.recent[path] = (
                            (explicit, now) if explicit or not clean else (names, stamp)
                        )
                        if clean:
                            yield clean, names
                    self.offsets[path] = (ino, stream.tell())
            except (OSError, RuntimeError):
                continue


def notify():
    if sys.platform == "darwin":
        try:
            subprocess.run(
                [
                    "/usr/bin/osascript",
                    "-e",
                    'display notification "有新建议待确认。打开本机收件箱查看，尚未写入。" with title "SkillTrail"',
                ],
                capture_output=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass


class Desktop:
    def __init__(self, home, codex, origin, agents=None, start=True):
        self.home, self.codex = home, codex
        self.agents = agents or Path.home() / ".agents/skills"
        self.file = home / "private" / "windows.json"
        self.lock = threading.RLock()
        self.event = threading.Event()
        self.all = self.file.exists()
        self.single = live.Trial(home, origin, start=not self.all and start)
        self.single_started = bool(self.single.config and not self.all and start)
        self.active = self.all and json.loads(versions.read(self.file))["active"]
        self.catalog = {}
        self.tail = None
        self.last_catalog = self.last_notice = 0
        self.latest = self.count = 0
        self.status = "正在连接" if self.active else "已暂停"
        if start:
            threading.Thread(target=self.run, daemon=True).start()

    @property
    def config(self):
        return self.all or self.single.config

    def ready(self):
        return (self.home / "engine/bin/python").is_file() and (
            self.home / "models" / live.WEIGHTS
        ).is_file()

    def state(self):
        with self.lock:
            if not self.all:
                return self.single.state()
            return dict(
                scope="all",
                active=self.active,
                status=self.status,
                engine=live.LABEL,
                reviewed=self.count,
                latest=self.latest,
                names=list(self.catalog),
                locations={k: v.location for k, v in self.catalog.items()},
                single=bool(self.single.config),
            )

    def control(self, active, scope=None):
        if type(active) is not bool or scope not in (None, "all", "single", "off"):
            raise ValueError("监听选项无效")
        with self.lock:
            if scope == "off" and self.all and not active:
                self.file.unlink()
                self.active = self.all = False
                self.tail = None
                self.catalog = {}
                self.latest = self.count = 0
                return self.state() or {}
            if scope == "off":
                raise ValueError("请选择当前监听范围")
            if scope == "single" or (not self.all and scope is None):
                if not self.single.config:
                    raise ValueError("未配置单窗口")
                if self.all:
                    if not self.single_started:
                        self.single.active = False
                        threading.Thread(target=self.single.run, daemon=True).start()
                        self.single_started = True
                    self.file.unlink()
                    self.all = self.active = False
                    self.tail = None
                return self.single.control(active)
            if active:
                if not self.ready():
                    raise ValueError("请先安装本机离线引擎和模型")
                with closing(Store(self.home / "local").db) as db:
                    if db.execute(
                        "SELECT 1 FROM settings WHERE k='project' AND v!=''"
                    ).fetchone():
                        raise ValueError("请先断开项目接入，避免重复接收")
                self.sync()
                if not self.catalog:
                    raise ValueError("未发现可管理的用户 Skill")
            tail = Tail(self.codex / "sessions") if active else None
            self.file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not self.all and self.single.active:
                self.single.control(False)
            versions.replace(
                self.file,
                versions.read(self.file) if self.file.exists() else None,
                json.dumps(dict(active=active)),
            )
            self.all = True
            self.active = active
            self.tail = tail
            self.status = "已连接" if active else "已暂停"
            self.event.set()
            return self.state()

    def sync(self):
        found = routing.discover(self.codex, self.agents)
        if found != self.catalog:
            store = Store(self.home / "local")
            with closing(store.db), store.db:
                for n, e in list(found.items()):
                    try:
                        store.register(e.path, e.description[:150], alias=n)
                    except (OSError, ValueError):
                        del found[n]
            self.catalog = found
        self.last_catalog = time.monotonic()

    def step(self):
        with self.lock:
            if not self.active:
                return
            if time.monotonic() - self.last_catalog > 12:
                self.sync()
            if self.tail is None:
                self.tail = Tail(self.codex / "sessions")
            tail = self.tail
            if self.status in {"正在连接", "会话暂不可用"}:
                self.status = "已连接"
        for text, recent in tail.scan(self.catalog):
            with self.lock:
                if self.tail is not tail or not self.active:
                    return
                self.status = "正在本机判断"
            try:
                answer = live.evaluate(self.home, text, general=True)
                with self.lock:
                    if self.tail is not tail or not self.active:
                        return
                    self.count += 1
                    self.sync()
                    obj = routing.propose(text, answer, self.catalog, recent)
                    if not obj:
                        self.status = "仅本次 · 未留存"
                        continue
                    store = Store(self.home / "local")
                    with closing(store.db), store.db:
                        if obj["target"] and obj["rule"] in versions.read(
                            self.catalog[obj["target"]].path
                        ):
                            self.status = "已有同样规则"
                            continue
                        if store.rows(
                            "SELECT 1 FROM proposal WHERE rule=? AND target=? AND status='ignored'",
                            obj["rule"],
                            obj["target"],
                        ):
                            self.status = "已忽略相同建议"
                            continue
                        ident = store.save_candidate(obj)
                        item = store.item(ident)
                        if item["status"] != "pending":
                            self.status = "已采纳过"
                            continue
                    self.latest = ident
                    self.status = "有建议待确认"
                    if item["seen"] == 1 and time.monotonic() - self.last_notice > 60:
                        self.last_notice = time.monotonic()
                        threading.Thread(target=notify, daemon=True).start()
            except Exception:
                if self.tail is tail:
                    self.status = "推理失败 · 未写入"

    def run(self):
        while True:
            try:
                self.step()
            except Exception:
                if self.active:
                    self.status = "会话暂不可用"
            self.event.wait(1.6 if self.active else 30)
            self.event.clear()
