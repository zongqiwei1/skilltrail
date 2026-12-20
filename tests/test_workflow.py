"""End-to-end filesystem tests, always under a disposable home."""

import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from skilltrail.analysis import classify, model_review
from skilltrail.checks import check, replay
from skilltrail.store import Store, fixture
from skilltrail import bridge, versions as v


class Review(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.s = Store(self.root / "demo", True)
        self.addCleanup(self.s.db.close)
        self.p = self.s.item(1)
        self.act = dict(
            op="accept",
            id=1,
            kind=self.p["kind"],
            rule=self.p["rule"],
            target=self.p["target"],
        )
        self.file = Path(self.s.getskill(self.p["target"])["path"])

    def apply(self, d):
        preview = self.s.change(d)
        with self.s.db:
            self.s.change(dict(d, apply=True, token=preview["token"]))

    def test_sandbox(self):
        self.assertEqual(len(self.s.state()["proposals"]), 4)
        self.assertEqual(self.s.state()["history"], [])
        self.assertTrue(self.root in self.file.parents)
        self.assertEqual(self.s.item(2)["target"], "summit-stats")

    def test_evidence_is_not_permission(self):
        before = self.file.read_bytes()
        self.assertIn(self.p["rule"], self.s.change(self.act)["diff"])
        with self.assertRaises(ValueError):
            self.s.change(dict(self.act, apply=True, token="no"))
        self.assertEqual(before, self.file.read_bytes())

    def test_changed_since_preview(self):
        preview = self.s.change(self.act)
        self.file.write_text("edited outside")
        with self.assertRaises(ValueError):
            self.s.change(dict(self.act, apply=True, token=preview["token"]))
        self.assertEqual(self.file.read_text(), "edited outside")

    def test_undo_after_refresh(self):
        before = self.file.read_bytes()
        self.apply(self.act)
        self.assertEqual(self.s.item(1)["status"], "active")
        self.apply(dict(op="upgrade", target=self.p["target"]))
        self.assertIn(self.p["rule"], self.file.read_text())
        with self.assertRaises(ValueError):
            self.s.change(dict(op="undo", id=1))
        self.apply(dict(op="undo", id=2))
        self.apply(dict(op="undo", id=1))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.s.item(1)["status"], "pending")

    def test_local_edits_block_upgrade(self):
        self.file.write_text("modified")
        with self.assertRaises(ValueError):
            self.s.change(dict(op="upgrade", target=self.p["target"]))

    def test_no_duplicate_pending(self):
        with self.s.db:
            ident = self.s.ingest(self.p["quote"], [self.p["target"]])
        self.assertEqual(ident, 1)
        self.assertEqual(self.s.item(ident)["seen"], 2)

    def test_ignore_and_return(self):
        original = self.file.read_bytes()
        self.s.action({"cmd": "ignore", "id": 1})
        with self.assertRaises(ValueError):
            self.s.change(self.act)
        self.s.action({"cmd": "restore", "id": 1})
        self.assertEqual(self.p, self.s.item(1))
        self.assertEqual(self.file.read_bytes(), original)

    def test_refuse_symlinks(self):
        real = self.file.with_name("elsewhere")
        self.file.rename(real)
        self.file.symlink_to(real)
        with self.assertRaises(ValueError):
            self.s.change(self.act)

    def test_record_check_without_saving_artifact(self):
        self.apply(self.act)
        result = self.s.verify(1, b"# zzz")
        self.assertEqual(result["status"], "review")
        self.assertNotIn("zzz", str(self.s.state()))

    def test_disabled_network_model_does_not_run(self):
        with patch("urllib.request.build_opener") as network:
            self.s.ingest("以后要给出访问说明")
            network.assert_not_called()

    def test_optional_model_contract(self):
        class Result(io.BytesIO):
            pass

        response = {
            "reusable": True,
            "target": "trail-web",
            "rule": "Show sources",
            "reason": "Repeated",
        }
        with patch("urllib.request.build_opener") as network:
            network.return_value.open.return_value = Result(
                json.dumps({"response": json.dumps(response)}).encode()
            )
            self.assertEqual(
                model_review(self.p, ["trail-web"], "local:model"), response
            )
            self.assertEqual(
                network.return_value.open.call_args.args[0].host, "127.0.0.1:11434"
            )
        self.assertFalse(self.s.state()["history"])

    def test_live_bridge(self):
        local = Store(self.root / "local")
        self.addCleanup(local.db.close)
        fake = self.root / "codex"
        project = self.root / "field"
        project.mkdir()
        path = fake / "skills" / "report-web" / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(fixture("report-web", "前端开发"))
        initial = {
            "hooks": {
                "Stop": [{"hooks": [{"type": "command", "command": "existing-tool"}]}]
            }
        }
        config = fake / "hooks.json"
        config.write_text(json.dumps(initial))
        d = {"cmd": "connect", "names": ["report-web"], "project": str(project)}
        for _ in range(2):
            with local.db:
                bridge.connect(local, self.root, fake, d)
        self.assertEqual(len(json.loads(config.read_text())["hooks"]["Stop"]), 2)

        def send(kind, at=project, **data):
            payload = dict(
                hook_event_name=kind, cwd=str(at), session_id="example", **data
            )
            out = subprocess.check_output(
                [sys.executable, str(bridge.APP), "--home", str(self.root), "hook"],
                input=json.dumps(payload).encode(),
            )
            return json.loads(out)

        send("UserPromptSubmit", at=self.root, prompt="以后要检查移动端")
        self.assertEqual(local.state()["proposals"], [])
        send("PostToolUse", tool_input={"command": "cat " + str(path)})
        send("UserPromptSubmit", prompt="以后移动端要检查固定宽度")
        self.assertEqual(local.item(1)["target"], "report-web")
        self.assertNotIn(v.MARK, path.read_text())
        op = dict(
            op="accept",
            id=1,
            kind="viewport",
            target="report-web",
            rule=local.item(1)["rule"],
        )
        local.change(dict(op, apply=True, token=local.change(op)["token"]))
        (project / "sample.html").write_text("<main>Sample</main>")
        (self.root / "outer.html").write_text("<main>Not in scope</main>")
        send("UserPromptSubmit", prompt="请使用 $report-web")
        send(
            "Stop", last_assistant_message="[demo](sample.html) [outer](../outer.html)"
        )
        self.assertEqual(len(local.state()["checks"]), 1)
        self.assertEqual(local.state()["checks"][0]["status"], "fail")
        with local.db:
            bridge.connect(local, self.root, fake, {"cmd": "disconnect"})
        self.assertEqual(json.loads(config.read_text()), initial)
        send("UserPromptSubmit", prompt="以后请加正文")
        self.assertEqual(len(local.state()["proposals"]), 1)


class Signals(unittest.TestCase):
    def test_skip(self):
        for s in (
            "早上好",
            "仅这次不要署名",
            "是不是有误？",
            "这次先不要执行",
            "12月3日收入错了",
        ):
            self.assertIsNone(classify(s, []))

    def test_ambiguity_and_redaction(self):
        result = classify("以后不要出现 test@example.test", [], ["one", "two"])
        self.assertNotIn("example", str(result))
        self.assertFalse(result["target"])

    def test_quoted_condition_compiles_to_check(self):
        rule = classify("以后必须包含「版本说明」", [])
        self.assertEqual(rule["kind"], "custom")
        self.assertEqual(rule["pattern"], "版本说明")
        self.assertFalse(rule["forbidden"])

    def test_conflicting_evidence_abstains(self):
        rule = classify(
            "今后手机端不要横向滚动", [{"name": "deck"}, {"name": "frontend"}], ["deck"]
        )
        self.assertEqual(rule["target"], "")

    def test_no_custom_host(self):
        with self.assertRaises(ValueError):
            v.upstream("https://example.test/test/skill")
        with self.assertRaises(ValueError):
            v.upstream("https://github.com/a/b/blob/main/../../SKILL.md")

    def test_old_and_new(self):
        for name in ("decimal", "title", "sections", "viewport"):
            first = replay(name)[0]
            self.assertNotEqual(first["before"]["status"], "pass")
            self.assertEqual(first["after"]["status"], "pass")

    def test_custom(self):
        self.assertEqual(check("custom", "Hello", "Hello", True)["status"], "fail")
        self.assertEqual(check("custom", "Hello", "Hello")["status"], "pass")
        self.assertEqual(check("review", "Hi")["status"], "review")

    def test_narrow_layout(self):
        html = '<meta name="viewport" content="width=device-width"><style>div{width:700px}</style>'
        self.assertEqual(check("viewport", html)["status"], "review")

    def test_missing_data_not_passed(self):
        for text in ("", "N/A", "a,--", "a,1,2"):
            self.assertEqual(check("decimal", text)["status"], "review")

    def test_real_pptx_container(self):
        buf = io.BytesIO()
        with ZipFile(buf, "w") as zip:
            zip.writestr(
                "ppt/slides/slide1.xml",
                '<root><sp><ph type="title"/><t>背景</t></sp></root>',
            )
        self.assertEqual(check("title", buf.getvalue())["status"], "review")
        with self.assertRaises(ValueError):
            check("title", b"PKbroken")


if __name__ == "__main__":
    unittest.main()
