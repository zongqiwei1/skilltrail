"""The scoped desktop adapter operates only on disposable, synthetic fixtures here."""

import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from skilltrail.live import Trial, candidate, message, new_rows, suggest
from skilltrail.store import Store


def event(text, sender="user"):
    return dict(
        type="response_item",
        payload=dict(
            type="message", role=sender, content=[dict(type="input_text", text=text)]
        ),
    )


class DesktopTrial(TestCase):
    def test_reads_only_new_user_entries(self):
        stream = io.BytesIO()
        for sender in ("developer", "assistant", "user"):
            stream.write(json.dumps(event("one", sender)).encode() + b"\n")
        stream.seek(0)
        self.assertEqual(list(new_rows(stream)), ["one"])

    def test_partial_record(self):
        row = json.dumps(event("ok")).encode()
        f = io.BytesIO(row)
        self.assertEqual(list(new_rows(f)), [])
        self.assertEqual(f.tell(), 0)
        f.seek(0, 2)
        f.write(b"\n")
        f.seek(0)
        self.assertEqual(list(new_rows(f)), ["ok"])

    def test_answer_without_suggestion(self):
        wrapped = '<send_user_message_question_reply>\n[{"question":"example","answer":"my words"}]\n</send_user_message_question_reply>'
        self.assertEqual(message(event(wrapped)), "my words")
        self.assertFalse(candidate("这次只修改报告里的柱状图。"))
        self.assertFalse(candidate("以后不要更改系统设置。"))

    def test_keep_scope_despite_model_text(self):
        text = "以后结合活动报名报告，只在指定折线图中标注分母"
        proposal = suggest(
            text, dict(decision="keep", rule="所有图都必须包含分母"), "sample"
        )
        self.assertIn("只在指定折线图中", proposal["rule"])
        self.assertIsNone(suggest(text, dict(decision="skip"), "sample"))

    def test_requires_confirmation(self):
        with TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            path = home / "example" / "SKILL.md"
            path.parent.mkdir()
            path.write_text("# Example")
            store = Store(home / "local")
            self.addCleanup(store.db.close)
            with store.db:
                store.register(path)
            trial = Trial(home, "127.0.0.1:0")
            trial.active = True
            trial.name = "example"
            with (
                patch("skilltrail.live.evaluate", return_value={"decision": "keep"}),
                patch("skilltrail.live.threading.Thread"),
            ):
                trial.handle("今后必须在活动报告中标出参与人数。", 0)
                trial.handle("今后必须在活动报告中标出参与人数。", 0)
                self.assertEqual(store.item(1)["seen"], 2)
                self.assertEqual(store.item(1)["status"], "pending")
                self.assertEqual(store.state()["history"], [])
                self.assertEqual(path.read_text(), "# Example")
