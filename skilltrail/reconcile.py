"""Find related instruction lines. No model output ever chooses a file or a line."""

import re
from difflib import SequenceMatcher
from . import versions

NEG = re.compile(
    r"禁止|不要|别再|不再|不得|不能|不允许|不写|不附|不加|无需|避免|移除|省略|严禁|不可|不应|不展示|不保留|never\b|no\b|must not|don't|do not|omit\b|exclude\b",
    re.I,
)
FILL = re.compile(
    r"今后|以后|往后|每次|一律|必须|应该|务必|请|统一|需要|都要|默认|始终|任何|所有|标注|注明|加上|附上|包含|提供|使用|显示|写明|出现|\b(always|must|include|use|show|add|the|a|an|to|in|on|at|all|every|should|please)\b",
    re.I,
)
PREFIX = re.compile(r"^([ \t]*(?:(?:[-*+]|\d+[.)、])\s+)?(?:\[[ xX]\]\s+)?)")
VALUE = re.compile(
    r"\d+(?:\.\d+)?|[一二两三四五六七八九十]+(?=[个位行字秒条版])|\b(?:one|two|three|four|five|json|csv|xml|markdown|pdf|html|yaml)\b",
    re.I,
)
TERM = re.compile(r"[\w]+", re.UNICODE)


def canonical(text):
    return "".join(TERM.findall(text.lower()))


SUBJECTS = [
    re.compile(expr, re.I)
    for expr in (
        r"手机号码?|电话(?:号码?)?|联系电话|联系方式|phone number",
        r"电子邮件|邮箱|e-?mail",
        r"地址|住址|通讯地点|收件地",
        r"姓名|真实名字|本名",
        r"分秒|时间戳|时间码|time ?stamp",
    )
]
SCOPE = [
    ("封面", "正文"),
    ("摘要", "明细"),
    ("标题", "正文"),
    ("内部版", "公开版"),
    ("桌面端", "手机端"),
]


def relation(a, b):
    if canonical(a) == canonical(b):
        return "duplicate"
    neg_a, neg_b = bool(NEG.search(a)), bool(NEG.search(b))

    def features(t):
        s = FILL.sub(" ", NEG.sub(" ", t.lower()))
        flat = canonical(s)
        toks = set(re.findall("[a-z][a-z0-9_-]{2,}", s)) | set(
            re.findall(r"(?=([\u4e00-\u9fff]{2}))", s)
        )
        return flat, toks

    x, s = features(a)
    y, t = features(b)
    if not x or not y:
        return ""
    if neg_a == neg_b and x == y:
        return "duplicate"
    shared = len(s & t)
    different = VALUE.findall(a.lower()) != VALUE.findall(b.lower())
    changed = neg_a != neg_b or different
    near = shared >= 2 and (shared / max(1, min(len(s), len(t))) >= 0.38 or shared >= 4)
    if neg_a != neg_b and any(x.search(a) and x.search(b) for x in SUBJECTS):
        return "conflict"
    if changed and shared and (near or min(len(s), len(t)) <= 2 or shared >= 3):
        return "conflict"
    if changed and (
        set(re.findall(r"[A-Z]{2,}", a)) & set(re.findall(r"[A-Z]{2,}", b))
    ):
        return "related"
    if near or (
        max(len(x), len(y)) < 601 and SequenceMatcher(None, x, y).ratio() >= 0.75
    ):
        return "related"
    return ""


def instructions(text):
    fence = ""
    comment = False
    header = text.lstrip("\ufeff").startswith(("---\n", "---\r\n"))
    scope = ""
    for idx, raw in enumerate(text.splitlines(keepends=True)):
        line = raw.strip()
        if header:
            if idx and line in ("---", "..."):
                header = False
            continue
        if fence:
            if line.startswith(fence):
                fence = ""
            continue
        if line.startswith(("```", "~~~")):
            fence = line[:3]
            continue
        if comment or "<!--" in line:
            comment = "-->" not in line
            continue
        if line.startswith("#"):
            scope = line.lstrip("# ")[:100]
            continue
        if (
            not line
            or line.startswith((">", "|", "---", "!["))
            or raw.startswith(("    ", "\t"))
        ):
            continue
        pref = PREFIX.match(raw)[1]
        content = raw[len(pref) :].rstrip()
        if not content:
            continue
        yield idx, scope, pref, content


def replace_clause(line, rule):
    # Preserve independent requirements on the same line, including scope.
    chunks = re.split(r"([，,；;])", line)
    if len(chunks) == 1:
        return rule
    updated = re.split(r"([，,；;])", rule)
    if len(updated) == len(chunks):
        delta = [i for i in range(0, len(chunks), 2) if chunks[i] != updated[i]]
        if len(delta) == 1 and relation(chunks[delta[0]], updated[delta[0]]):
            chunks[delta[0]] = updated[delta[0]]
            return "".join(chunks)
    found = [i for i in range(0, len(chunks), 2) if relation(chunks[i], rule)]
    if len(found) != 1:
        return None
    i = found[0]
    original = chunks[i]
    content = rule if i == len(chunks) - 1 else rule.rstrip("。.!！")
    chunks[i] = original[: len(original) - len(original.lstrip())] + content
    return "".join(chunks)


def plan(old, rule, resolve=None, choice=None):
    rule = rule.strip()
    # Reuse all single-line validation; matching fenced examples is insufficient.
    versions.validate(rule)
    if resolve not in (None, "replace", "separate"):
        raise ValueError("请选择处理方式")
    matches = []
    for i, scope, pref, line in instructions(old):
        rel = relation(line, rule)
        if rel:
            if any(
                (first in line and second in rule) or (second in line and first in rule)
                for first, second in SCOPE
            ):
                rel = "scope"
            matches.append(dict(line=i + 1, scope=scope, text=line[:600], kind=rel))
    if choice:
        if (
            not isinstance(choice, dict)
            or matches
            or resolve != "replace"
            or type(choice.get("line")) is not int
            or choice.get("anchor") != anchor(old, choice["line"])
        ):
            raise ValueError("选中的原句已变化，请重新预览")
        for i, scope, _, line in instructions(old):
            if i + 1 == choice["line"]:
                matches = [
                    dict(line=i + 1, scope=scope, text=line[:600], kind="related")
                ]
                break
        if not matches:
            raise ValueError("该位置不是可替换的独立指令")
    dupe = any(r["kind"] == "duplicate" for r in matches)
    conflict = any(r["kind"] == "conflict" for r in matches)
    can_replace = bool(
        len(matches) == 1
        and matches[0]["kind"] != "scope"
        and len(matches[0]["text"]) < 600
        and not re.search(r"[。；;！!？?]\s*\S", matches[0]["text"])
    )
    replacement = replace_clause(matches[0]["text"], rule) if can_replace else None
    can_replace = bool(replacement)
    reason = (
        "已有等价规则，无需再次写入"
        if dupe
        else "新旧要求可能冲突，请核对适用范围"
        if conflict
        else "发现相关规则，请比较范围和条件"
        if matches
        else ""
    )
    info = dict(
        matches=matches[:8],
        count=len(matches),
        duplicate=dupe,
        conflict=conflict,
        reason=reason,
        canReplace=can_replace and not dupe,
        canSeparate=bool(matches and not dupe and not conflict),
    )
    if matches:
        if resolve == "replace" and info["canReplace"]:
            idx = matches[0]["line"] - 1
            lines = old.splitlines(keepends=True)
            orig = lines[idx]
            end = orig[len(orig.rstrip("\r\n")) :]
            lines[idx] = PREFIX.match(orig)[1] + replacement + end
            return "".join(lines), info
        if resolve != "separate" or not info["canSeparate"]:
            return None, info
    elif resolve:
        raise ValueError("原文件已变化，请重新预览")
    return versions.patch(old, rule), info


def anchor(text, number):
    return versions.digest(text + "\x00" + str(number))


def neighbors(home, old, rule):
    """Optional semantic lookup. Similarity is never authority to delete text."""
    from . import semantic
    import subprocess

    if not semantic.available(home):
        raise ValueError("请先安装 MiniLM 检索组件")
    candidates = list(instructions(old))
    if not candidates:
        return []
    if len(candidates) > 320:
        raise ValueError("超过 320 行可比较指令，请先手动分段核对。没有裁剪文件。")
    try:
        query, *docs = semantic.vectors(
            home, [rule] + [line[:500] for _, _, _, line in candidates]
        )
    except (subprocess.SubprocessError, OSError, ValueError) as ex:
        raise ValueError("语义检索暂时不可用。请手动核对已有指令。") from ex
    scores = [sum(x * y for x, y in zip(query, doc)) for doc in docs]
    matches = []
    for n in sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:4]:
        idx, scope, _, line = candidates[n]
        if scores[n] < 0.32:
            continue
        matches.append(
            dict(
                scope=scope,
                line=idx + 1,
                text=line[:600],
                anchor=anchor(old, idx + 1)
                if len(line) < 600 and not re.search(r"[。；;！!？?]\s*\S", line)
                else None,
            )
        )
    return matches
