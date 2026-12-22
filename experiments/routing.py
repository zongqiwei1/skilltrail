"""Recount published predictions or replay synthetic inputs through a disposable listener."""

import argparse
import csv
import json
from pathlib import Path
import re
import statistics

HERE = Path(__file__).resolve().parent
MODES = ("original", "retrieval", "adaptive")


def fixtures():
    batches = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    seen = set()
    for batch in batches.values():
        names = set(batch["catalog"])
        if any(not re.fullmatch("[a-z]+", name) for name in names):
            raise ValueError("Invalid synthetic skill identifier")
        for case in batch["cases"]:
            key = case["id"]
            if key in seen or not re.fullmatch("[A-Z][0-9]{2}", key):
                raise ValueError(f"Invalid or duplicate case {key}")
            if case["task"] not in names | {None} or case["expected"] not in names | {"?", "-"}:
                raise ValueError(f"Unknown fixture in {key}")
            seen.add(key)
    return batches


def recorded(batches):
    with (HERE / "results.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    cases = [(c, set(b["catalog"])) for b in batches.values() for c in b["cases"]]
    if len(cases) != len(rows):
        raise ValueError("Incomplete result table")
    for (case, names), row in zip(cases, rows):
        if any(case[k] != row[k] for k in ("id", "expected")):
            raise ValueError(f"Case or label mismatch for {case['id']}")
        if any(row[mode] not in names | {"?", "-"} for mode in MODES):
            raise ValueError(f"Invalid result for {case['id']}")
    return rows


def score(rows, mode, groups):
    selected = [r for r in rows if r["id"][0] in groups]
    return sum(r[mode] == r["expected"] for r in selected), len(selected)


def summary(rows, mode):
    print(f"\n{mode}   n={len(rows)}")
    for label, groups in (
        ("原题未点名", "PSNH"), ("新题未点名", "X"), ("合计未点名", "PSNHX"),
        ("正确跳过", "TY"), ("正确留空", "UZ"), ("点名或调用", "EC"),
    ):
        hits, count = score(rows, mode, groups)
        if count:
            print(f"  {label}  {hits}/{count}")
    manual = [r["id"] for r in rows if r["id"][0] in "PSNHX" and r[mode] == "?"]
    print("  有目标但需手选", len(manual), *manual)
    if mode + "_calls" in rows[0]:
        print("  Qwen 调用", sum(int(r[mode + "_calls"]) for r in rows))


def recount(rows):
    for mode in ("pilot_keywords", "pilot_first", "original"):
        hits, count = score(rows, mode, "PSNH")
        print(f"首轮探索 {mode}  {hits}/{count}")
    for mode in MODES:
        summary(rows, mode)
    print("\n新版两组决策不同", *(r["id"] for r in rows if r["retrieval"] != r["adaptive"]))
    both = [r for r in rows if int(r["original_calls"]) and int(r["processed"])]
    print("两版都进入处理的样本数", len(both))
    for mode in ("original", "adaptive"):
        ms = statistics.median(int(r[mode + "_ms"]) for r in both)
        print(f"  {mode} 扫描耗时中位数 {ms} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", choices=MODES, help="Run inference instead of recounting CSV")
    parser.add_argument("--source", type=Path, help="Path to an extracted 8d6239c for --run original")
    parser.add_argument("--batch", choices=("basic", "indirect", "new"))
    args = parser.parse_args()
    batches = fixtures()
    rows = recorded(batches)
    if not args.run:
        if args.batch or args.source:
            parser.error("--batch and --source require --run")
        recount(rows)
        return
    if (args.run == "original") != bool(args.source):
        parser.error("Use --source only with --run original and supply the old checkout")
    from replay import route_batch, use_source

    use_source(args.source or HERE.parent)
    predictions = []
    for name, batch in batches.items():
        if args.batch is None or args.batch == name:
            predictions.extend(route_batch(batch, args.run))
    summary(predictions, args.run)
    reference = {r["id"]: r[args.run] for r in rows}
    diff = [r["id"] for r in predictions if r[args.run] != reference[r["id"]]]
    print("与归档目标不同的题目", len(diff), *diff)


if __name__ == "__main__":
    main()
