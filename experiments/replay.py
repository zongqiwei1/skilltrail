"""Temporary model-only environment for the routing and paired experiments."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


def use_source(path):
    path = path.resolve()
    if not (path / "skilltrail/windows.py").is_file():
        raise SystemExit("Expected a SkillTrail source tree")
    sys.path.insert(0, str(path))


@contextmanager
def sandbox(*, retrieval=True, generation=True):
    from skilltrail.live import WEIGHTS

    installed = Path(os.getenv("SKILLTRAIL_HOME") or Path.home() / ".skilltrail").expanduser()
    links = []
    if retrieval:
        links += ["semantic", "models/minilm"]
    if generation:
        links += ["engine", "models/" + WEIGHTS]
    with TemporaryDirectory(prefix="trail-eval-") as directory:
        root = Path(directory).resolve()
        home, codex = root / ".skilltrail", root / ".codex"
        (home / "models").mkdir(parents=True)
        for name in links:
            src = (installed / name).resolve()
            if not src.exists():
                raise SystemExit(f"Missing {name}. See docs/LOCAL.md")
            (home / name).symlink_to(src)
        with patch.dict(os.environ, HOME=str(root), CODEX_HOME=str(codex),
                        SKILLTRAIL_HOME=str(home)):
            yield home, codex


def emit(path, text, role="user"):
    if role == "call":
        payload = dict(type="function_call", name="exec_command",
                       arguments=json.dumps({"cmd": "cat " + text}))
    else:
        kind = "input_text" if role == "user" else "output_text"
        payload = dict(type="message", role=role, content=[dict(type=kind, text=text)])
        if role == "assistant":
            payload["phase"] = "final_answer"
    row = dict(type="response_item", timestamp=datetime.now(timezone.utc).isoformat(),
               payload=payload)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def proposals(home):
    with closing(sqlite3.connect(home / "local/trail.sqlite")) as db:
        db.row_factory = sqlite3.Row
        return {r["id"]: dict(r) for r in db.execute("SELECT * FROM proposal")}


def route_batch(batch, mode):
    from skilltrail import windows

    catalog = batch["catalog"]
    with sandbox(generation=mode != "retrieval") as (home, codex), patch.object(
        windows, "notify", lambda: None
    ), patch.object(windows.live, "evaluate", wraps=windows.live.evaluate) as model:
        sessions = codex / "sessions/2026/01/01"
        sessions.mkdir(parents=True)
        originals = {}
        for key, item in catalog.items():
            skill = codex / "skills" / key / "SKILL.md"
            skill.parent.mkdir(parents=True)
            originals[skill] = (
                f"---\nname: {key}\ndescription: {item['description']}\n---\n\n"
                f"# {key}\n\n仅用于虚构测试。\n"
            )
            skill.write_text(originals[skill], encoding="utf-8")
        app = windows.Desktop(home, codex, "localhost", agents=home / "unused", start=False)
        app.control(True, "all")
        if set(app.catalog) != set(catalog) or not app.semantic_ok:
            raise RuntimeError("Unexpected catalog or unavailable MiniLM")
        for case in batch["cases"]:
            key, task = case["id"], case["task"]
            session = sessions / (key + ".jsonl")
            if task:
                emit(session, catalog[task]["prompt"])
                if key.startswith("C"):
                    emit(session, str(codex / "skills" / task / "SKILL.md"), "call")
                emit(session, catalog[task]["reply"], "assistant")
                app.step()
            before = proposals(home)
            count = model.call_count
            emit(session, case["feedback"])
            app.step()
            if app.status.startswith("推理失败") or not app.semantic_ok:
                raise RuntimeError(f"Inference failure in {key}")
            calls = model.call_count - count
            changes = [p for k, p in proposals(home).items() if p != before.get(k)]
            if len(changes) > 1 or (mode == "retrieval" and calls):
                raise RuntimeError(f"Unexpected proposals or model calls in {key}")
            actual = (changes[0]["target"] or "?") if changes else "-"
            if any(p.read_text(encoding="utf-8") != text for p, text in originals.items()):
                raise RuntimeError(f"Unexpected skill edit in {key}")
            print(key, actual, f"Qwen={calls}", flush=True)
            yield {"id": key, mode: actual, "expected": case["expected"], mode + "_calls": calls}
