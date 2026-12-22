"""Build a local shortlist, then let the offline LLM choose an ID or abstain."""

from dataclasses import dataclass
import re
import subprocess

from . import live, memory, routing

LABEL = live.LABEL + " · 语义匹配"
UNCLEAR = "多个技能相近或线索不足，请核对适用范围"
CONFLICT = "当前任务与纠正指向不同技能，请核对目标"
LIMIT = 3


@dataclass(frozen=True)
class Result:
    target: str
    basis: str
    decision: str
    ranked: bool = False
    degraded: bool = False


def signals(text, catalog, similarities):
    """Blend language-independent cosine with capped evidence from the local index."""
    lexical = routing.scores(text, catalog)
    return {n: similarities[n] + 0.045 * min(6, score) for score, n, _ in lexical}


def confident(scores):
    first, second = (sorted(scores.values(), reverse=True) + [0, 0])[:2]
    return first >= 0.46 and first - second >= 0.055


def shared_topic(text, catalog):
    """Matching only a topic shared by sibling skills isn't a scope decision."""
    scores = routing.scores(text, catalog)
    if len(scores) < 2:
        return False
    (first, _, a), (second, _, b) = scores[:2]
    return second >= 3 and first - second < 0.45 and a == b


def brief(name, entry):
    # The first sentence generally defines the purpose. Later text often contains
    # exclusions, cross references or examples of *other* skills.
    first = re.split(r"[。！？\n]", memory.excerpt(entry.description, 110))[0]
    return name[:44] + " · " + first[:72]


def shortlist(text, turns, catalog, index):
    tasks = [t[0] for t in turns]
    answers = [t[1] for t in turns if t[1]]
    queries = [text, *tasks, *answers[-1:]]
    sims = index.search(catalog, queries)
    feedback = signals(text, catalog, sims[0])
    evidence = feedback
    source = "反馈内容"
    conflict = False
    ambiguous = shared_topic(text, catalog)
    if tasks:
        # Keep short follow-ups ("再精简一点") from erasing a useful task.
        task_scores = [signals(t, catalog, v) for t, v in zip(tasks, sims[1:])]
        strongest = max(
            range(len(tasks)), key=lambda j: max(task_scores[j].values()) + 0.055 * j
        )
        main = task_scores[strongest]
        topical = routing.route(text, catalog)[0]
        current = routing.route(tasks[strongest], catalog)[0]
        lead = max(main, key=main.get)
        if topical and (current or (confident(main) and max(main.values()) > 0.55)):
            conflict = (
                topical != (current or lead)
                and feedback[lead] < feedback[topical] - 0.13
            )
        if max(main.values()) >= 0.35 and (not topical or topical == lead or conflict):
            source = "本窗口近期任务"
            ambiguous = shared_topic(tasks[strongest], catalog) and not topical
            evidence = {n: 0.82 * main[n] + 0.18 * feedback[n] for n in catalog}
            if answers:
                evidence = {n: 0.9 * evidence[n] + 0.1 * sims[-1][n] for n in catalog}
    ordered = sorted(evidence, key=evidence.get, reverse=True)
    choices = {str(i): n for i, n in enumerate(ordered[:LIMIT], 1)}
    payload = {
        "近期对话": [
            {"任务": user[:135], "答复": answer[:75]} for user, answer in turns
        ],
        "候选": {key: brief(n, catalog[n]) for key, n in choices.items()},
    }
    return payload, choices, evidence, source, conflict, ambiguous


def decide(home, text, evidence, catalog, index):
    explicit = routing.mentions(text, catalog)
    known = set(evidence.names) & catalog.keys()
    if explicit or known or not catalog:
        target, basis = routing.route(text, catalog, known)
        answer = live.evaluate(home, text, general=True)
        return Result(target, basis, answer["decision"])
    try:
        payload, options, scores, source, conflict, ambiguous = shortlist(
            text, evidence.turns, catalog, index
        )
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        # Never infer context from the last sentence alone if the encoder is offline.
        answer = live.evaluate(home, text, general=True)
        target = "" if evidence.turns else routing.route(text, catalog)[0]
        return Result(
            target,
            "语义检索不可用，仅按当前反馈匹配"
            if target
            else "语义检索不可用，请选择目标",
            answer["decision"],
            degraded=True,
        )
    answer = live.evaluate(home, text, general=True, ranking=payload)
    pick = options.get(answer.get("pick"), "")
    target = ""
    basis = CONFLICT if conflict else UNCLEAR
    if pick and not conflict and not ambiguous:
        lead = options["1"]
        # Require independent support. Retrieval alone cannot promote a candidate.
        lex = routing.route(text, catalog)[0]
        if source == "本窗口近期任务":
            supported = (
                scores[pick] >= 0.39
                and scores[lead] - scores[pick] < 0.08
                and (pick == lead or not confident(scores))
            )
        else:
            supported = (pick == lex and scores[pick] >= 0.31) or (
                not lex and pick == lead and scores[lead] >= 0.55 and confident(scores)
            )
        if supported:
            target = pick
            basis = f"{source} · 语义检索后由本机模型从 {len(options)} 项中选出"
    return Result(target, basis, answer["decision"], True)


def proposal(text, result):
    obj = live.suggest(text, {"decision": result.decision}, result.target)
    if obj:
        # Strip conversational lead-ins, never invent instructions from earlier turns.
        directive = re.sub(
            r"^(?:这里|这儿|这个)?(?:你)?又(?:漏了|忘了)[，,。 ]+(?:之后|以后|今后)?",
            "",
            obj["rule"],
        )
        if len(directive) >= 4:
            obj["rule"] = directive
        obj.update(
            title="指定文字检查" if obj["pattern"] else "工作偏好",
            basis=result.basis,
            engine=LABEL if result.ranked else live.LABEL + " · 全窗口",
        )
    return obj
