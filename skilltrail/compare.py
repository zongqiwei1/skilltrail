"""Paired, same-task trials. Only aggregate outcomes may enter SQLite."""

import json
from pathlib import Path
import subprocess
import threading

from .checks import check

SLOT = threading.Lock()


def generate(home, task, versions):
    from .live import WEIGHTS

    python = home / "engine/bin/python"
    model = home / "models" / WEIGHTS
    if not (python.is_file() and model.is_file()):
        raise ValueError("尚未配置本机 Qwen，请先按接入设置完成安装。")
    if not SLOT.acquire(blocking=False):
        raise ValueError("本机已有一组对照运行中，请稍后再试。")
    try:
        p = subprocess.run(
            [
                str(python),
                "-IB",
                str(Path(__file__).with_name("generate.py")),
                str(model),
            ],
            input=json.dumps(dict(task=task, versions=versions), ensure_ascii=False),
            cwd=home,
            encoding="utf-8",
            capture_output=True,
            timeout=240,
            env={
                "PATH": "/usr/bin:/bin",
                "LANG": "en_US.UTF-8",
                "HOME": str(home),
                "GGML_METAL_DEVICES": "0",
                "HF_HUB_OFFLINE": "1",
            },
        )
        if p.returncode == 42:
            raise ValueError("版本过长或模型无法处理此输入，未裁剪任何版本。")
        if p.returncode:
            raise ValueError("模型运行失败，请检查离线环境。未记录结果。")
        out = json.loads(p.stdout)
        if len(out) != 2 or any(not a["text"].strip() for a in out):
            raise ValueError("未获得两份有效结果，请重试")
        return out
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise ValueError("本地运行失败或超时，未记录结果。") from exc
    finally:
        SLOT.release()


def evaluate(home, pair, task, guard="", exclude=""):
    task = task.strip()
    if not 1 <= len(task) <= 2000 or max(len(guard), len(exclude)) > 120:
        raise ValueError("请填写 1–2000 字的同一任务，约束最多 120 字")
    if guard.strip() and guard.strip() == exclude.strip():
        raise ValueError("必含和禁用的文字相同")
    versions = pair["versions"]
    if any(len(v) > 16000 for v in versions):
        raise ValueError("文件过长，无法完整运行两版。请使用真实作品分别核验。")
    outputs = generate(home, task, versions)
    rules = [pair["test"], *pair["guards"]]
    for pattern, forbidden in [(guard.strip(), False), (exclude.strip(), True)]:
        if pattern:
            rules.append(
                dict(
                    kind="custom",
                    pattern=pattern,
                    forbidden=forbidden,
                    rule=("禁用" if forbidden else "保留") + "「" + pattern + "」",
                )
            )
    rows = []
    for rule in rules:
        results = [
            check(
                rule["kind"],
                a["text"],
                rule.get("pattern", ""),
                rule.get("forbidden", False),
            )
            for a in outputs
        ]
        rows.append(dict(label=rule["rule"], before=results[0], after=results[1]))
    a, b = rows[0]["before"]["status"], rows[0]["after"]["status"]
    regression = sum(
        x["before"]["status"] == "pass" and x["after"]["status"] != "pass"
        for x in rows[1:]
    )
    unresolved = sum(x["after"]["status"] != "pass" for x in rows[1:])
    verdict = (
        "truncated"
        if any(not x["complete"] for x in outputs)
        else "regression"
        if regression or (a == "pass" and b != "pass")
        else "review"
        if unresolved or "review" in (a, b)
        else "improved"
        if a == "fail" and b == "pass"
        else "same"
        if a == b == "pass"
        else "failed"
    )
    return dict(
        verdict=verdict,
        outputs=outputs,
        rows=rows,
        regressions=regression,
        unresolved=unresolved,
    )
