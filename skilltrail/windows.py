"""Opt-in, append-only observation of local Codex sessions. Never replays a backlog."""

from contextlib import closing
from datetime import datetime
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import threading
import time

from . import live, memory, ranker, routing, semantic, versions, reconcile
from .store import Store


def records(stream, since, catalog):
    """Yield user text, final reply evidence and skill IDs. Ignore tool outputs and partial lines."""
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
            elif (
                p.get("role") == "assistant"
                and p.get("type") == "message"
                and p.get("phase") in (None, "final_answer")
            ):
                # Neither reasoning, intermediate commentary nor tool outputs.
                output = " ".join(
                    x["text"]
                    for x in p.get("content", [])
                    if x.get("type") == "output_text" and isinstance(x.get("text"), str)
                )
                if output:
                    yield memory.Reply(output)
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

    def scan(self, catalog, finals=False):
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
                        if path not in self.recent:
                            if len(self.recent) >= memory.MAX_THREADS:
                                oldest = min(
                                    self.recent, key=lambda k: self.recent[k].updated
                                )
                                del self.recent[oldest]
                            self.recent[path] = memory.Thread()
                        thread = self.recent[path]
                        thread.expire(time.monotonic())
                        if (
                            finals
                            and isinstance(item, memory.Reply)
                            and thread.waiting
                            and thread.turns
                        ):
                            task = thread.turns[-1][1]
                            name, basis = routing.route(task, catalog, thread.names)
                            if (
                                name
                                and not memory.PRIVATE.search(item.text)
                                and not memory.analysis.SECRET.search(item.text)
                            ):
                                yield item, name
                        candidate = thread.observe(item, catalog)
                        if candidate:
                            yield candidate
                    self.offsets[path] = (ino, stream.tell())
            except (OSError, RuntimeError):
                continue
        now = time.monotonic()
        for path, thread in list(self.recent.items()):
            thread.expire(now)
            if now - thread.updated >= memory.TTL or not path.exists():
                del self.recent[path]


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
        config = json.loads(versions.read(self.file)) if self.all else {}
        self.active = self.all and config["active"]
        self.finals = config.get("finals") is True
        self.catalog = {}
        self.index = semantic.Index(home)
        self.semantic_ok = semantic.available(home)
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
        return self.has_model() or semantic.available(self.home)

    def has_model(self):
        return (self.home / "engine/bin/python").is_file() and (
            self.home / "models" / live.WEIGHTS
        ).is_file()

    def state(self):
        with self.lock:
            if not self.all:
                return self.single.state()
            return dict(
                scope="all",
                finals=self.finals,
                active=self.active,
                status=self.status,
                engine=live.LABEL if self.has_model() else "MiniLM · 本机检索",
                semantic=self.semantic_ok,
                reviewed=self.count,
                latest=self.latest,
                names=list(self.catalog),
                locations={k: v.location for k, v in self.catalog.items()},
                single=bool(self.single.config),
            )

    def auto_checks(self, enabled):
        with self.lock:
            if not self.all or type(enabled) is not bool:
                raise ValueError("需要先接入全窗口")
            fresh = Tail(self.codex / "sessions") if self.active else None
            versions.replace(
                self.file,
                versions.read(self.file),
                json.dumps(dict(active=self.active, finals=enabled)),
            )
            self.finals = enabled
            # Don't apply a broader scope to messages from before opt-in.
            self.tail = fresh
            self.event.set()
            return self.state()

    def control(self, active, scope=None):
        if type(active) is not bool or scope not in (None, "all", "single", "off"):
            raise ValueError("监听选项无效")
        with self.lock:
            if scope == "off" and self.all and not active:
                self.file.unlink()
                self.active = self.all = self.finals = False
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
                    self.all = self.active = self.finals = False
                    self.tail = None
                return self.single.control(active)
            if active:
                if not self.ready():
                    raise ValueError("请先安装 MiniLM 检索或本机 Qwen 模型")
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
                json.dumps(dict(active=active, finals=self.finals)),
            )
            self.all = True
            self.active = active
            self.tail = tail
            self.index = semantic.Index(self.home)
            self.semantic_ok = semantic.available(self.home)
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
        for text, evidence in tail.scan(self.catalog, self.finals):
            with self.lock:
                if self.tail is not tail or not self.active:
                    return
                self.sync()
                catalog = self.catalog
                if isinstance(text, memory.Reply):
                    if not self.finals or evidence not in catalog:
                        continue
                    # Do not read linked files, follow URLs or store excerpts.
                    if re.search(r"\]\([^)]*\)|https?://", text.text):
                        continue
                    store = Store(self.home / "local")
                    with closing(store.db), store.db:
                        rules = store.rows(
                            "SELECT * FROM proposal WHERE status='active' AND kind IN ('custom','condition','title','sections') AND target=?",
                            evidence,
                        )
                        results = [
                            store.verify(row["id"], text.text, source="final")
                            for row in rules
                        ]
                    if results:
                        self.status = (
                            "最终回复 · 需核对"
                            if any(r["status"] != "pass" for r in results)
                            else "最终回复 · 已初筛"
                        )
                    continue
                index = self.index
                self.status = "正在本机判断"
            try:
                result = ranker.decide(
                    self.home,
                    text,
                    evidence,
                    catalog,
                    index,
                    adaptive=self.semantic_ok,
                    offline=self.has_model(),
                )
                with self.lock:
                    if self.tail is not tail or not self.active:
                        return
                    self.count += 1
                    self.sync()
                    if result.ranked:
                        self.semantic_ok = True
                    elif result.degraded:
                        self.semantic_ok = False
                    obj = ranker.proposal(text, result)
                    if not obj:
                        self.status = "仅本次 · 未留存"
                        continue
                    if catalog != self.catalog:
                        obj.update(target="", basis="候选技能已变化，请重新核对目标")
                    store = Store(self.home / "local")
                    with closing(store.db), store.db:
                        if obj["target"] and any(
                            reconcile.canonical(obj["rule"])
                            == reconcile.canonical(line)
                            for _, _, _, line in reconcile.instructions(
                                versions.read(self.catalog[obj["target"]].path)
                            )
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
