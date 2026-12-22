"""Opt-in, project-scoped Codex hook adapter. Never persists raw sessions."""

import json
from pathlib import Path
import re
import shlex
import sys
import time
from urllib.parse import unquote

from .versions import digest, read, replace
from .checks import MAX

EVENTS = ("UserPromptSubmit", "PostToolUse", "Stop")
EXTENSIONS = {
    "title": (".pptx", ".md"),
    "viewport": (".html", ".htm"),
    "sections": (".md", ".txt"),
    "decimal": (".summary.csv",),
    "condition": (".md", ".txt", ".csv"),
    "custom": (".md", ".txt", ".html", ".csv"),
}
APP = Path(__file__).resolve().parents[1] / "run.py"


def available(codex):
    roots = [codex / "skills", Path.home() / ".agents/skills"]
    choices = {}
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*/SKILL.md")):
            if (
                path.parent.name.startswith(".")
                or path.resolve() != path
                or not path.is_file()
                or path.stat().st_size > 256 * 1024
            ):
                continue
            choices.setdefault(path.parent.name, path)
    return choices


def command(home):
    return shlex.join([sys.executable, str(APP), "--home", str(home), "hook"])


def configure(codex, home, enable):
    codex.mkdir(exist_ok=True, parents=True)
    path = codex / "hooks.json"
    original = read(path) if path.exists() else None
    config = json.loads(original or "{}")
    hooks = config.setdefault("hooks", {})
    ours = command(home)
    for key in EVENTS:
        groups = []
        for group in hooks.get(key, []):
            remaining = [h for h in group.get("hooks", []) if h.get("command") != ours]
            if remaining or "hooks" not in group:
                groups.append(dict(group, hooks=remaining) if remaining else group)
        if enable:
            groups.append(
                {"hooks": [{"type": "command", "command": ours, "timeout": 5}]}
            )
        if groups:
            hooks[key] = groups
        else:
            hooks.pop(key, None)
    if original is not None or enable:
        replace(path, original, json.dumps(config, ensure_ascii=False, indent=2) + "\n")


def connect(store, home, codex, d):
    if store.demo:
        raise ValueError("演示工作区不接收真实事件")
    if d["cmd"] == "discover":
        return {"available": list(available(codex))}
    if d["cmd"] == "disconnect":
        configure(codex, home, False)
        store.set("project", "")
        store.db.execute("DELETE FROM context")
        return {}
    if d["cmd"] != "connect":
        raise ValueError("未知操作")
    project = Path(d["project"]).expanduser().resolve()
    if (
        not d["project"].strip()
        or not project.is_dir()
        or project in (Path.home(), Path("/"))
    ):
        raise ValueError("请指定单个项目目录，不要选择整个主目录")
    opts = available(codex)
    names = list(dict.fromkeys(d["names"]))
    if not names or any(n not in opts for n in names):
        raise ValueError("请在可用列表中勾选 Skill")
    for name in names:
        store.register(opts[name])
    store.set("enabled", json.dumps(names))
    store.set("project", str(project))
    store.db.execute("DELETE FROM context")
    configure(codex, home, True)
    return {}


def in_scope(path, project):
    return path == project or project in path.parents


def artifacts(message, cwd, root):
    # Only explicitly linked output files, no recursive directory scans.
    links = re.findall(r"\]\(([^)\n]+)\)", message[:16000])
    for link in dict.fromkeys(links[:10]):
        if "://" in link or link.startswith("~"):
            continue
        path = (cwd / unquote(link)).resolve()
        if in_scope(path, root) and path.is_file() and path.stat().st_size <= MAX:
            yield path


def event(store, e):
    project = store.setting("project")
    kind = e.get("hook_event_name")
    if not project or not e.get("cwd") or not e.get("session_id") or kind not in EVENTS:
        return {}
    cwd = Path(e["cwd"]).resolve()
    root = Path(project)
    if not in_scope(cwd, root):
        return {}
    names = json.loads(store.setting("enabled") or "[]")
    session = digest(e["session_id"])
    now = int(time.time())
    store.db.execute("DELETE FROM context WHERE updated<?", (now - 1800,))
    rows = store.rows("SELECT * FROM context WHERE session=?", session)
    known = json.loads(rows[0]["names"]) if rows else []
    remembered = known
    if kind == "PostToolUse":
        # Do not store tool inputs or outputs. A read path is a hint, not proof.
        tool = json.dumps(e.get("tool_input", {}), ensure_ascii=False)[:5000]
        found = [n for n in names if "/" + n + "/SKILL.md" in tool]
        if found:
            remembered = list(dict.fromkeys(known + found))
    if kind == "UserPromptSubmit":
        text = e.get("prompt") or ""
        explicit = [
            n for n in names if "$" + n in text or "/" + n + "/SKILL.md" in text
        ]
        remembered = explicit
        captured = store.ingest(text, known, explicit, allowed=names)
        if captured and not explicit:
            remembered = known
    output = {}
    if kind == "Stop" and len(known) == 1:
        rules = store.rows(
            "SELECT * FROM proposal WHERE status='active' AND target=?", known[0]
        )
        issues = total = 0
        for path in (
            artifacts(e.get("last_assistant_message") or "", cwd, root) if rules else []
        ):
            for rule in rules:
                if path.name.lower().endswith(EXTENSIONS.get(rule["kind"], ())):
                    try:
                        check = store.verify(
                            rule["id"], path.read_bytes(), source="hook"
                        )
                        total += 1
                        issues += int(check["status"] != "pass")
                    except (OSError, ValueError):
                        pass
        if rules and not total:
            output = {
                "systemMessage": "SkillTrail · 未找到可检查的授权文件链接或可执行检查，请手动核对。"
            }
        if issues:
            output = {
                "systemMessage": f"SkillTrail · 本轮 {total} 项检查中有 {issues} 项需查看，请打开本地检查记录。"
            }
    store.db.execute(
        "INSERT OR REPLACE INTO context VALUES (?,?,?)",
        (session, json.dumps(remembered), now),
    )
    return output
