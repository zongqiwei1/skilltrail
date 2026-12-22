"""Keep evidence and suggested rules separate. High precision cues are local."""

import re

HABIT = re.compile(
    r"从今(?:天|起)|今后|以后|往后|下(?:次|回)|始终|默认|每次|每回|一律|一直|一向|惯例|长期|"
    r"统一|反复|屡次|总是|老是|(?:已经|都|第)?[一二三四五六七八九十两几多\d]+[次回遍]了?|"
    r"\b(?:from now on|in (?:the )?future|going forward|every time|always|never|by default)\b",
    re.I,
)
RECUR = re.compile(
    r"每回|每次|都得|(?:第|已经|好)[一二三四五六七八九十两几多\d]+[次回遍]|反复|老是|一直|一向|总是"
)
EN = re.compile(
    r"\b(?:from now on|in (?:the )?future|going forward|by default|each time|every time)\b",
    re.I,
)
QUESTION = re.compile(
    r"(?:好吗|行吗|可以吗|好不好|可以不可以|行不行|可以么|好么)[?？。！!]*$"
)
QUOTES = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|『[^』]*』|"[^"]*"')
EXAMPLE = re.compile(
    r"错误示范|反例是|举个反例|示例[是为]|原话[为是]|引用区|举例来说|转述|请解释|"
    r"模拟对话|不要(?:记|保留|采纳|写入|记录)|别(?:记|保存|收录)|不必(?:记|保留)|"
    r"\b(?:bad example|do not (?:store|save|remember)|just (?:this|for)|only for this)\b",
    re.I,
)
SINGLE = re.compile(
    r"这(?:个|只|款|件|张|份|条|页|道|一版|段|版|次)|本(?:次|轮|稿|篇|版)|"
    r"(?:改成|改为|换成|修改为|应该是|调整为).{0,6}[\d一二三四五六七八九十百千万]"
)


def transient(text):
    outer = QUOTES.sub("", text)
    if re.search(
        r"仅这次|本次仅|一次性|这回先|^今天请|这次只|本次只|这次先|本轮先", text
    ):
        return True
    if EXAMPLE.search(text) or (
        outer != text and not HABIT.search(outer) and HABIT.search(text)
    ):
        return True
    return bool(SINGLE.search(text) and not HABIT.search(outer))


def habitual(text):
    return bool(
        HABIT.search(text)
        and not transient(text)
        and not re.search("为什么|是不是|能否|会不会|有没有|能不能|是否", text)
    )


def polite(text):
    return bool(QUESTION.search(text) and habitual(text) and len(text) > 10)


def distill(text, target=""):
    # Extract only the user's own actionable clause. Never invent omitted objects.
    t = " ".join(text.split())
    if target:
        t = re.sub(r"^\$" + re.escape(target) + r"(?:\s+|[，,]+)", "", t)
    if habitual(t):
        t = QUESTION.sub("", t).rstrip("，, ")
        t = re.sub(r"^(?:以后|今后|往后)[，, ]*", "", t)
        parts = re.split("[,，]", t, maxsplit=1)
        if (
            len(parts) == 2
            and len(parts[1]) >= 5
            and re.search("这已经|好几次|又忘了|又漏了|反复说", parts[0])
            and not re.search("仅|只有|针对|如果|当|除非", parts[0])
        ):
            t = parts[1]
        t = re.sub(r"^(?:以后|今后|往后|下次|下回)[，, ]*", "", t)
    return t or text
