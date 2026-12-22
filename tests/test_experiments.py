"""Keep the public evidence auditable without any models or user data."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from experiments import replay, routing


class ExperimentTests(TestCase):
    def test_published_scores_include_skips_and_abstentions(self):
        rows = routing.recorded(routing.fixtures())
        self.assertEqual(len(rows), 80)
        self.assertEqual(routing.score(rows, "pilot_keywords", "PSNH"), (18, 36))
        self.assertEqual(routing.score(rows, "pilot_first", "PSNH"), (22, 36))
        for mode, hits in zip(routing.MODES, (30, 41, 42)):
            self.assertEqual(routing.score(rows, mode, "PSNHX"), (hits, 52))
        self.assertEqual(routing.score(rows, "adaptive", "X"), (12, 16))
        self.assertEqual(routing.score(rows, "adaptive", "TY"), (16, 16))
        self.assertEqual(routing.score(rows, "adaptive", "UZ"), (6, 6))
        self.assertEqual(routing.score(rows, "adaptive", "EC"), (6, 6))
        self.assertEqual(sum(int(r["original_calls"]) for r in rows), 62)
        self.assertEqual(sum(int(r["adaptive_calls"]) for r in rows), 12)
        changes = [r["id"] for r in rows if r["retrieval"] != r["adaptive"]]
        self.assertEqual(changes, ["X03"])

    def test_expected_labels_are_checked_before_scoring(self):
        batches = routing.fixtures()
        batches["basic"]["cases"][0]["expected"] = "?"
        with self.assertRaisesRegex(ValueError, "mismatch"):
            routing.recorded(batches)

    def test_retrieval_excludes_generator_and_workspace(self):
        with TemporaryDirectory() as source, patch.dict(os.environ, SKILLTRAIL_HOME=source):
            for entry in ("models/minilm", "semantic", "engine", "local", "private"):
                (Path(source) / entry).mkdir(parents=True)
            with replay.sandbox(generation=False) as (home, codex):
                self.assertEqual(set(p.name for p in home.iterdir()), {"models", "semantic"})
                self.assertEqual(set(p.name for p in (home / "models").iterdir()), {"minilm"})
                self.assertFalse(codex.exists())
                self.assertEqual(Path.home(), home.parent)
                self.assertEqual(Path(os.environ["CODEX_HOME"]), codex)
            self.assertFalse(home.exists())
            self.assertEqual(os.environ["SKILLTRAIL_HOME"], source)
