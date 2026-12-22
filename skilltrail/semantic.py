"""Multilingual retrieval. Only skill vectors are cached, never conversation vectors."""

import json
import math
from pathlib import Path
import subprocess

from . import memory


def available(home):
    return all(
        (home / f).is_file()
        for f in (
            "semantic/bin/python",
            "models/minilm/model.onnx",
            "models/minilm/tokenizer.json",
        )
    )


def vectors(home, texts):
    proc = subprocess.run(
        [
            str(home / "semantic/bin/python"),
            "-IB",
            str(Path(__file__).with_name("embed.py")),
            str(home / "models/minilm"),
        ],
        cwd=home / "private",
        input=json.dumps(texts, ensure_ascii=False),
        encoding="utf-8",
        capture_output=True,
        check=True,
        timeout=45,
        env={
            "PATH": "/usr/bin:/bin",
            "LANG": "en_US.UTF-8",
            "HF_HUB_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "TOKENIZERS_PARALLELISM": "false",
        },
    )
    rows = json.loads(proc.stdout)
    if len(rows) != len(texts) or any(
        len(v) != 384 or not all(math.isfinite(x) for x in v) for v in rows
    ):
        raise ValueError("本机向量格式异常")
    return rows


def profile(name, entry):
    return name[:60] + " " + memory.excerpt(entry.description, 160)


class Index:
    def __init__(self, home):
        self.home = home
        self.documents = {}

    def search(self, catalog, queries):
        docs = {name: profile(name, entry) for name, entry in catalog.items()}
        new = [text for text in docs.values() if text not in self.documents]
        rows = vectors(self.home, [*queries, *new])
        self.documents.update(zip(new, rows[len(queries) :]))
        self.documents = {doc: self.documents[doc] for doc in docs.values()}
        return [
            {
                name: sum(a * b for a, b in zip(query, self.documents[doc]))
                for name, doc in docs.items()
            }
            for query in rows[: len(queries)]
        ]
