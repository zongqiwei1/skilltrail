"""Transparent synthetic benchmark for the offline baseline. No model calls."""

from pathlib import Path
import json
from skilltrail.store import EXAMPLES
from skilltrail.analysis import classify


def run():
    catalog = [dict(name=x[0], description=x[1]) for x in EXAMPLES]
    catalog.extend([dict(name="photo-log"), dict(name="library-release")])
    cases = [
        json.loads(x)
        for x in (Path(__file__).parent / "examples/feedback.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    tp = fp = fn = right = routed = 0
    for n, c in enumerate(cases, 1):
        target = c["target"]
        p = classify(c["text"], catalog, c.get("used", []))
        actual = p["target"] if p else None
        if p and target is not None:
            tp += 1
            if target:
                routed += 1
                right += int(target == actual)
        elif p:
            fp += 1
        elif target is not None:
            fn += 1
        if actual != target:
            print(f"case {n:02} expected={target!r} got={actual!r} | {c['text']}")
    print(f"N={len(cases)} TP={tp} FP={fp} FN={fn} TN={len(cases) - tp - fp - fn}")
    print(
        f"Precision={tp}/{tp + fp} ({tp / (tp + fp):.1%}) Recall={tp}/{tp + fn} ({tp / (tp + fn):.1%})"
    )
    print(
        f"Routing given a true positive with one target={right}/{routed} ({right / routed:.1%})"
    )


if __name__ == "__main__":
    run()
