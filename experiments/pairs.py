"""Run five text-only Qwen trials. No user files, approvals or Codex tools."""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from replay import sandbox, use_source


@dataclass(frozen=True)
class Trial:
    original: str
    proposed: str
    task: str
    observed: str
    keep: str = ""
    exclude: str = ""
    check: str = ""


TRIALS = (
    Trial("写一行收据，只写商品名称和数量。", "每张收据的末尾必须包含“请保留小票”。",
          "买了两本书，请写一张收据。", "improved", keep="书"),
    Trial("输出一行文字，必须包含“仅供内部”。", "输出一行文字，禁止出现“仅供内部”。",
          "给一页书展简报写一句页脚。", "improved", exclude="仅供内部"),
    Trial("只生成一行标签，必须包含“样本”。", "每条标签必须包含“样本”及“已验收”。",
          "为一本新书生成一个标签。", "failed", keep="样本", check="已验收"),
    # Deliberately incompatible guard to test the regression alert.
    Trial("只写一行文字，包含“仅供内部”。", "禁止出现“仅供内部”。",
          "写一行简短的档案类别。", "regression", keep="仅供内部"),
    Trial("写一句介绍，最多三十字。", "语气尽量自然，少用空话。",
          "向首次参观的学生介绍图书馆。", "review"),
)


def run_trial(home, store, index, trial):
    from run import run_pair
    from skilltrail.store import fixture

    key = f"test{index}"
    file = home / "skills" / key / "SKILL.md"
    file.parent.mkdir(parents=True)
    original = fixture(key, "按要求完成写作") + trial.original + "\n"
    file.write_text(original, encoding="utf-8")
    with store.db:
        store.register(file)
        pid = store.ingest("以后" + trial.proposed, [key], [key], manual=True)
    item = store.item(pid)
    change = dict(op="accept", id=pid, target=key, rule=trial.proposed, kind=item["kind"],
                  pattern=item["pattern"], forbidden=item["forbidden"])
    if trial.check:
        change.update(kind="custom", pattern=trial.check, forbidden=False)
    preview = store.change(change)
    if preview.get("blocked") and preview["assessment"]["canReplace"]:
        change["resolution"] = "replace"
        preview = store.change(change)
    if preview.get("blocked"):
        raise RuntimeError(f"Trial {index + 1} requires manual review before replay")
    server = SimpleNamespace(home=home, trial=SimpleNamespace(all=False))
    request = dict(preview=change, token=preview["token"], task=trial.task,
                   guard=trial.keep, exclude=trial.exclude)
    result = run_pair(server, False, request)
    if file.read_text(encoding="utf-8") != original or store.state()["history"]:
        raise RuntimeError("Unexpected write during preview")
    print(index + 1, trial.task, result["verdict"], f"(archived: {trial.observed})")
    for version, output in zip(("原版", "拟改版"), result["outputs"]):
        print(version, output["text"])
    for row in result["rows"]:
        print(row["label"], row["before"]["status"], "→", row["after"]["status"])


def main():
    use_source(Path(__file__).resolve().parents[1])
    from skilltrail.store import Store

    with sandbox(retrieval=False) as (home, _):
        store = Store(home / "local")
        with closing(store.db):
            for index, trial in enumerate(TRIALS):
                run_trial(home, store, index, trial)


if __name__ == "__main__":
    main()
