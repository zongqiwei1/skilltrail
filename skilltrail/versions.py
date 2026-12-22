"""Scoped SKILL.md writes with source tracking, guard checks and atomic replacement."""

import difflib
import hashlib
import os
from pathlib import Path
import re
import tempfile
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler

LIMIT = 256 * 1024
MARK = "\n<!-- SkillTrail: local rules -->\n"


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def read(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("需要小于 256 KB 的常规 SKILL.md 文件")
    return path.read_bytes().decode("utf-8")


def replace(path, expected, content):
    path = Path(path)
    if path.parent.resolve() != path.parent or path.is_symlink():
        raise ValueError("路径发生变化，请重新接入")
    if len(content.encode()) > LIMIT:
        raise ValueError("文件超过 256 KB")
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".skilltrail-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content.encode())
            stream.flush()
            os.fsync(stream.fileno())
        if expected is not None:
            os.chmod(name, path.stat().st_mode & 0o777)
            if read(path) != expected:
                raise ValueError("源文件已在外部修改，请重新预览")
        elif path.exists():
            raise ValueError("目标已存在")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def validate(rule):
    rule = rule.strip()
    if (
        not rule
        or len(rule) > 600
        or "\n" in rule
        or "\r" in rule
        or "<!--" in rule
        or "\x00" in rule
    ):
        raise ValueError("请使用一行 1–600 字的普通文字")
    if rule.startswith(("#", "---", "```", "~~~", ">", "|")):
        raise ValueError("请使用普通指令，勿插入标题、表格或代码块")


def patch(text, rule):
    rule = rule.strip()
    validate(rule)
    if MARK not in text:
        text += MARK + "\n## Local review rules\n"
    return text.rstrip() + "\n\n- " + rule + "\n"


def diff(old, new):
    lines = list(
        difflib.unified_diff(old.splitlines(), new.splitlines(), n=2, lineterm="")
    )[2:]
    return "\n".join(lines)


def upstream(url):
    m = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/blob/([A-Za-z0-9_./-]+/SKILL\.md)",
        url,
    )
    if not m or ".." in url:
        raise ValueError(
            "请输入公开的 GitHub 文件链接，形如 https://github.com/作者/仓库/blob/main/目录/SKILL.md"
        )

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        with build_opener(ProxyHandler({}), NoRedirect).open(
            "https://raw.githubusercontent.com/" + m[1] + "/" + m[2], timeout=10
        ) as resp:
            data = resp.read(LIMIT + 1)
        if len(data) > LIMIT or not data.lstrip().startswith(b"---"):
            raise ValueError()
        return data.decode()
    except Exception as e:
        raise ValueError("读取失败，请检查公开文件链接、网络与文件大小") from e


def merge(base, local, new):
    """Conservative three-way merge. Only untouched main text can be upgraded."""
    old, mark, tail = local.partition(MARK)
    if old != base or MARK in new:
        raise ValueError(
            "上游和本地存在独立修改，已阻止自动覆盖。请先手工核对两个版本。"
        )
    if new == old:
        raise ValueError("当前已是这个版本")
    return new + mark + tail
