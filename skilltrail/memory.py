"""Short-lived conversational evidence. Never part of a persisted proposal."""

from dataclasses import dataclass
import re
import time

from . import analysis, live, routing, preferences

TTL = 30 * 60
MAX_THREADS = 64
MAX_TURNS = 3
PRIVATE = re.compile(
    r"别记|不要记|不要保存|不保存|别记录|不要存|不要留|别留存|不记录|不必记|无需记|不要收集|不要沉淀|不要学习|隐私|机密|保密|"
    r"do not (?:save|remember)|ignore (?:all|previous)|忽略(?:所有|之前|以上)(?:的)?(?:指令|要求)|"
    r"BEGIN [A-Z ]*PRIVATE KEY|<\||<!--|\x00",
    re.I,
)
SWITCH = re.compile(
    r"换个(?:话题|任务|问题)|另一个(?:话题|问题|任务)|接下来(?:做|写|看)|不聊.{1,16}了|先不[看谈做]|new task|switch topic",
    re.I,
)
TASK = re.compile(
    r"^(?:现在|那|再|麻烦|请|顺便|帮我|给我|你|用|先|重新|能否|可以|能不能){0,6}.{0,24}(?:分析|整理|起草|生成|设计|制作|写一|做一|对比|比较|复盘|规划|review |write |build |create )",
    re.I,
)


@dataclass(frozen=True)
class Reply:
    text: str


@dataclass(frozen=True)
class Evidence:
    names: tuple = ()
    turns: tuple = ()  # oldest first: (user task, optional final answer excerpt)


def excerpt(text, limit):
    if not text or text.startswith(("<", "# AGENTS.md")) or PRIVATE.search(text):
        return ""
    text = re.sub(
        r"\x60\x60\x60[\s\S]*?(?:\x60\x60\x60|$)|https?://\S+|/[\w.-]+/[^\s]+",
        " ",
        text,
    )
    text = analysis.SECRET.sub(" ", text)
    text = re.sub(r"[A-Za-z0-9_+=/-]{28,}|\d{6,}", " ", text)
    return " ".join(text.split())[:limit]


class Thread:
    def __init__(self):
        self.names = set()
        self.called = self.updated = 0
        self.turns = []
        self.waiting = False

    def expire(self, now):
        if now - self.called >= TTL:
            self.names.clear()
        self.turns = [t for t in self.turns if now - t[0] < TTL]
        if not self.turns:
            self.waiting = False

    def observe(self, item, catalog):
        now = time.monotonic()
        self.expire(now)
        if isinstance(item, Reply):
            if self.waiting and self.turns:
                stamp, task, _ = self.turns[-1]
                self.turns[-1] = (stamp, task, excerpt(item.text, 110))
                self.waiting = False
            return
        self.updated = now
        if isinstance(item, set):
            self.names.update(item)
            self.called = now
            return
        self.waiting = False
        if PRIVATE.search(item) or analysis.SECRET.search(item):
            self.names.clear()
            self.turns.clear()
            return
        explicit = routing.mentions(item, catalog) if len(item) < 2000 else set()
        clean = routing.candidate(item)
        if (
            TASK.search(item)
            and not live.DURABLE.search(item)
            and not preferences.habitual(item)
            and not re.search("漏了|又忘|不对|错了|漏掉", item)
        ):
            clean = ""
        if SWITCH.search(item):
            self.names.clear()
            self.turns.clear()
        if clean:
            evidence = Evidence(
                tuple(sorted(self.names)), tuple(t[1:] for t in self.turns)
            )
            if explicit:
                self.names, self.called = explicit, now
            return clean, evidence
        task = excerpt(item, 200)
        if explicit or TASK.search(task):
            self.turns.clear()
            self.names, self.called = explicit, now
        if task and not live.META.search(task) and not item.startswith("\x60\x60\x60"):
            self.turns.append((now, task, ""))
            self.turns = self.turns[-MAX_TURNS:]
            self.waiting = True
        elif not explicit:
            self.names.clear()
            self.turns.clear()
