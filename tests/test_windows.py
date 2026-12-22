"""No real Codex home, model, network or notifications in these tests."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from skilltrail import windows, routing
from skilltrail.store import Store


def line(text, role="user", **meta):
    payload = dict(
        type="message", role=role, content=[dict(type="input_text", text=text)]
    )
    return json.dumps(dict(type="response_item", payload=payload, **meta)) + "\n"


class Windows(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.codex = self.home / "fake"
        self.sessions = self.codex / "sessions/2026/01/01"
        self.sessions.mkdir(parents=True)
        self.a = self.sessions / "a.jsonl"
        self.b = self.sessions / "b.jsonl"
        self.a.write_text(line("以后所有图表都要显示时间范围"))
        for name, desc in [
            ("week", "小程序单周数据复盘"),
            ("compare", "小程序周环比复盘"),
            ("docs", "Write product PRDs"),
            ("show", "演示文稿"),
        ]:
            self.skill(name, desc)
        for location in ("engine/bin/python", "models/" + windows.live.WEIGHTS):
            path = self.home / location
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        for method in ("skilltrail.windows.notify", "skilltrail.live.evaluate"):
            mock = patch(method, return_value={"decision": "keep"})
            self.model = mock.start()
            self.addCleanup(mock.stop)
        self.d = windows.Desktop(
            self.home, self.codex, "localhost", self.home / "other", start=False
        )
        self.d.control(True, "all")
        self.store = Store(self.home / "local")
        self.addCleanup(self.store.db.close)

    def skill(self, name, desc):
        path = self.codex / "skills" / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(
            f"---\nname: {name.split('/')[-1]}\ndescription: {desc}\n---\n# test"
        )
        return path

    def append(self, path, *items):
        with path.open("a") as f:
            f.writelines(items)
        self.d.step()

    def test_two_threads_and_no_backfill(self):
        self.append(self.a, line("使用 $week 生成报告"))
        self.append(self.b, line("使用 $compare 生成报告"))
        for path in (self.a, self.b):
            self.append(path, line("以后所有百分比都要附对比周期"))
        self.assertEqual(
            [p["target"] for p in self.store.state()["proposals"]], ["week", "compare"]
        )
        self.assertEqual(self.model.call_count, 2)
        self.assertEqual(self.store.state()["history"], [])
        self.assertEqual(self.store.item(1)["status"], "pending")

    def test_ambiguity_conflict_and_explicit(self):
        def choose(text, names=()):
            return routing.route(text, self.d.catalog, names)[0]

        self.assertEqual(choose("以后小程序复盘都要标明月份"), "")
        self.assertEqual(choose("以后小程序单周复盘都要标明月份"), "week")
        self.assertEqual(choose("以后小程序周环比都要标明月份"), "compare")
        self.assertEqual(choose("以后需求文档必须注明负责人", ["show"]), "")
        self.assertEqual(choose("以后 $docs 必须注明负责人", ["show"]), "docs")
        self.assertEqual(choose("以后 $docs 和 $show 都必须注明负责人"), "")

    def test_filters(self):
        for text in (
            "以后不要记住密码",
            "本次只改标题",
            "以后能否标注日期？",
            "这次先换个标题",
            "以后 token=abcdef",
            "以后把内容发到 https://example.org",
            "以后不要保存这些内容",
            "今天又错了",
        ):
            self.assertFalse(routing.candidate(text), text)
        self.append(
            self.b,
            line("每次必须补足标题", "assistant"),
            line("以后所有标题必须补足日期", timestamp="2000-01-01T00:00:00Z"),
        )
        self.model.assert_not_called()

    def test_pause_restart_partial_duplicate(self):
        self.d.control(False)
        self.append(self.a, line("每次都要列明项目负责人"))
        self.d.control(True)
        data = line("以后需求文档必须标明异常场景")
        self.append(self.b, "bad json\n", data[:-2])
        self.model.assert_not_called()
        self.append(self.b, data[-2:], data)
        self.assertEqual(self.store.item(1)["seen"], 2)
        with self.store.db:
            self.store.action(dict(cmd="ignore", id=1))
        self.append(self.a, data)
        self.assertEqual(len(self.store.state()["proposals"]), 1)
        self.assertEqual(self.d.state()["reviewed"], 3)

    def test_skip_stale_model_and_pause(self):
        self.model.return_value = {"decision": "skip"}
        self.append(self.a, line("以后都要带日期"))
        self.model.side_effect = lambda *args, **kw: self.d.control(False) or {}
        self.append(self.b, line("以后都要写明范围"))
        self.assertEqual(self.store.state()["proposals"], [])
        self.assertFalse(self.d.active)

    def test_read_path_and_new_skill(self):
        path = self.skill("nested/sub", "气象图")
        self.skill(".system/private", "只读")
        (self.codex / "skills" / "linked").symlink_to(path.parent)
        self.d.sync()
        self.assertEqual(len(self.d.catalog), 5)
        call = dict(type="function_call", name="exec_command", arguments=f"cat {path}")
        self.append(
            self.a,
            json.dumps(dict(type="response_item", payload=call)) + "\n",
            line("以后都要加上单位"),
        )
        self.assertEqual(self.store.item(1)["target"], "sub")
        self.assertNotIn("单位", path.read_text())
        self.assertEqual(self.d.state()["locations"]["sub"], "nested/sub/SKILL.md")

    def test_disconnect_and_restore_project_choice(self):
        self.d.control(False, "off")
        self.assertFalse(self.d.all)
        self.assertFalse(self.d.file.exists())
        self.append(self.a, line("以后需求文档要写验收标准"))
        self.model.assert_not_called()

    def test_multiple_references_or_ambiguous_theme(self):
        self.append(self.a, line("请用 $docs 完成这份方案。"))
        self.append(self.a, line("以后小程序复盘要标明周期。"))
        self.assertEqual(self.store.item(1)["target"], "")

    def test_new_thread_after_pause_and_restart(self):
        self.d.control(False)
        self.append(self.b, line("以后需求文档都要标明渠道"))
        again = windows.Desktop(
            self.home, self.codex, "localhost", self.home / "other", start=False
        )
        self.assertFalse(again.active)
        again.control(True)
        again.step()
        self.model.assert_not_called()
        self.assertTrue(again.active)
        self.assertEqual(len(again.catalog), 4)

    def test_model_failure_is_not_a_suggestion(self):
        self.model.side_effect = TimeoutError
        self.append(self.a, line("以后每次都要加入地点"))
        self.assertEqual(self.store.state()["proposals"], [])
        self.assertIn("失败", self.d.status)
