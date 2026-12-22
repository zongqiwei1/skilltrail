"""Local metadata retrieval. Paths, rule text and file changes never come from the model."""

from collections import Counter
from dataclasses import dataclass
import math
import os
from pathlib import Path
import re

from . import analysis, live, versions, preferences


@dataclass(frozen=True)
class Entry:
    path: Path
    location: str
    description: str


def discover(codex, agents):
    """Include nested user skills. Skip system, cache, links and ambiguous names."""
    found, collisions = {}, set()
    for root in (codex / "skills", agents):
        if not root.is_dir() or root.resolve() != root:
            continue
        for folder, dirs, files in os.walk(root, followlinks=False):
            base = Path(folder)
            dirs[:] = sorted(
                d
                for d in dirs
                if not d.startswith(".") and d not in {"node_modules", "__pycache__"}
            )
            if "SKILL.md" not in files or base == root:
                continue
            path = base / "SKILL.md"
            try:
                if (
                    path.resolve() != path
                    or not os.access(base, os.W_OK)
                    or not os.access(path, os.W_OK)
                ):
                    continue
                head = versions.read(path).partition("\n---")[0][:8192]
            except (ValueError, OSError, RuntimeError):
                continue
            named = re.search(r"""^name:[ \t]*["']?([\w.-]+)""", head, re.M)
            name = named[1] if named and base.parent != root else base.name
            if name in found and path != found[name].path:
                collisions.add(name)
                continue
            m = re.search(r"^description:[ \t]*(.*(?:\n[ \t]+[^\n]+)*)", head, re.M)
            desc = " ".join(m[1].strip(" >-|\"'").split()) if m else name
            if name and len(name) <= 128:
                found[name] = Entry(path, str(path.relative_to(root)), desc[:600])
    return {k: v for k, v in found.items() if k not in collisions}


def mentions(text, catalog):
    return {
        n
        for n, e in catalog.items()
        if "/" + e.location in text
        or re.search(
            r"(?<![a-zA-Z0-9_-])\$?" + re.escape(n) + r"(?![a-zA-Z0-9_-])", text, re.I
        )
    }


# Specific vocabulary bridges English-only metadata and Chinese feedback.
TOPICS = [
    (
        r"单周|单期|单一周期|只(?:看|分析|做)(?:这|上|本|最近一)周",
        r"单周|单期|单一周期|single.week",
    ),
    (
        r"周环比|双周|相邻两周|上周比|两周对比|(?:对比|比较|对照).{0,5}(?:两周|2周)|(?:上周|本周|这周).{0,5}(?:前一周|上上周|上周)|(?:前|上|最近|这)[七7]天.{0,18}(?:前|上)[七7]天",
        r"周环比|相邻两周|双周|weekly.comparison",
    ),
    (r"需求文档|产品需求|\bprd\b|验收标准|验收条件", r"需求文档|product.doc|\bprds?\b"),
    (r"述职|转正答辩|年终总结", r"述职|年终总结|work.report"),
    (r"文献汇报|论文汇报|文献精读", r"文献|论文|paper.review"),
    (r"流程图|时序图|mermaid", r"mermaid|流程图|时序图"),
    (r"横幅|banner", r"横幅|banner"),
    (r"配音|旁白|语速", r"voice|配音|旁白"),
    (r"字体|字重", r"font|字体"),
    (r"小程序", r"小程序|mini.program"),
    (
        r"线性图标|描边图标",
        r"线性功能图标|(?:^|[_. -])line(?:[_. -]icons?)?\b|outline.icons?",
    ),
    (r"双色图标|面性图标", r"双色面性|duotone"),
    (r"幻灯片|ppt|演示文稿", r"ppt|deck|slide|演示文稿|幻灯片|presentation"),
    (r"网页|前端", r"frontend|web|前端|网页"),
]
NOISE = set(
    "以后 今后 下次 每次 必须 报告 需要 一律 所有 标题 内容 统一 记住 应该 不能 不要 默认 必须 保留 规则 使用 生成 加上 模板 修改 保持 建议".split()
)


def tokens(s):
    return (set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", s)) - NOISE) | set(
        re.findall(r"[a-z][a-z0-9]{2,}", s.lower())
    )


def scores(text, catalog):
    query = tokens(text)
    documents = {k: tokens(k + " " + v.description) for k, v in catalog.items()}
    freq = Counter(t for terms in documents.values() for t in terms)
    scored = []
    for name, e in catalog.items():
        overlap = query & documents[name]
        points = sum(1 / math.sqrt(freq[t]) for t in overlap)
        head = name + " " + re.split("[。！？]", e.description[:90])[0]
        signals = [
            m[0]
            for cue, desc in TOPICS
            if (m := re.search(cue, text, re.I)) and re.search(desc, head, re.I)
        ]
        score = points + 3 * len(signals)
        scored.append((score, name, signals or sorted(overlap)[:3]))
    scored.sort(reverse=True)
    return scored


def route(text, catalog, recent=()):
    named = mentions(text, catalog)
    unclear = ("", "多项线索相近或信息不足，请选择适用的 Skill")
    if named:
        return (
            (next(iter(named)), "反馈中明确提及该 Skill")
            if len(named) == 1
            else unclear
        )
    scored = scores(text, catalog)
    best, second = (scored + [(0, "", [])] * 2)[:2]
    confident = best[0] >= 1.85 and best[0] - second[0] >= max(0.85, best[0] * 0.22)
    known = set(recent) & catalog.keys()
    if len(known) == 1:
        name = next(iter(known))
        if (confident and name != best[1]) or (
            best[0] >= 3
            and not any(n == name and score >= best[0] * 0.60 for score, n, _ in scored)
        ):
            return "", "本窗口调用记录与反馈主题不同，请核对目标"
        return name, "本窗口近期使用了该 Skill" + ("，主题也吻合" if confident else "")
    if confident and (not known or best[1] in known):
        return best[1], "匹配技能名称或说明中的主题 · " + "、".join(best[2])
    return unclear


def candidate(raw):
    if (
        not 3 <= len(raw) <= 480
        or raw.startswith(("<", "# ", "```"))
        or re.search(r"https?://|```|<!--|\x00", raw)
    ):
        return ""
    if (
        live.TEMP.search(raw)
        or analysis.ONCE.search(raw)
        or preferences.transient(raw)
        or (live.QUESTION.search(raw) and not preferences.polite(raw))
        or live.META.search(raw)
    ):
        return ""
    if re.search(
        r"别记|不要保存|别记录|不要保存|不要存|不要留|别留存|不记录|不必记|无需记|不要收集|不要沉淀|不要学习|(?:这个|本次|这次|今天|只对这份).{0,10}(?:就|仅|只|用|改)|do not (?:save|remember)",
        raw,
        re.I,
    ):
        return ""
    if not (
        live.DURABLE.search(raw)
        or preferences.RECUR.search(raw)
        or preferences.EN.search(raw)
        or analysis.CORRECTION.search(raw)
        or re.search("漏了|又忘|搞反|请统一|不允许|不应该", raw)
    ):
        return ""
    if re.search(
        r"今天|昨天|本月|这周|本周|\d{1,2}月\d{1,2}日|\d{4}-\d\d-\d\d", raw
    ) and not live.DURABLE.search(raw):
        return ""
    if analysis.SECRET.search(raw):
        return ""
    # The preferred output is never copied out of the preceding conversation.
    # Bare references to "this format" are not rules that can stand on their own.
    if re.fullmatch(
        r"(?:那|好|就|都|以后|之后|今后|下次|每次|请|按|用|照|照着|保持|沿用|统一|还是|，|\s)*"
        r"(?:这|那|上面|刚才|之前)(?:个|种|样|份|的)*(?:格式|样式|方案|风格|做法|模板|方式|版本)?"
        r"(?:来|做|写|改|执行|处理|就行|吧|了|。|！|\s)*",
        raw,
    ):
        return ""
    return analysis.scrub(raw)
