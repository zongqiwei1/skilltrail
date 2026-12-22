"""Upgrade contracts. All content is generated under temporary roots."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import json

import run
from skilltrail import checks, compare, reconcile, routing, windows
from skilltrail.store import Store, fixture


class ReconcileTests(TestCase):
    def test_preview_policy_on_ten_synthetic_edits(self):
        # "replace" offers a preview. Only "append" can proceed without resolving a conflict.
        cases = (
            ("禁止在任何引文旁标注录音时间戳。", "引用原话都要附上录音时间戳。", "replace"),
            ("保留两位小数。", "保留三位小数。", "replace"),
            ("需要标注来源。", "必须注明来源。", "duplicate"),
            ("必须保留页码，禁止出现“内部稿”。", "必须包含“内部稿”。", "replace"),
            ("严禁泄露个人手机号。", "电话必须完整展示。", "replace"),
            ("标题不能为空。禁止出现作者名字。\n不要出现作者名字。", "必须包含作者名字。", "block"),
            ("海报四周预留出血。", "每张图片都要有字幕。", "append"),
            ("~~~\n禁止出现页码。\n~~~", "必须包含页码。", "append"),
            ("封面禁止出现页码。", "正文必须包含页码。", "separate"),
            ("每次输出 JSON。", "每次输出 CSV。", "replace"),
        )
        for old, new, expected in cases:
            with self.subTest(old=old):
                original = fixture("book", "通用要求") + old + "\n"
                preview, info = reconcile.plan(original, new)
                self.assertEqual(preview is not None, expected == "append")
                self.assertEqual(info["duplicate"], expected == "duplicate")
                self.assertEqual(info["canReplace"], expected == "replace")
                self.assertEqual(info["canSeparate"], expected == "separate")
                self.assertEqual(info["conflict"], expected in ("replace", "block"))

    def test_detect_duplicate_and_conflicts(self):
        pairs = [
            ("禁止在任何引文旁标注录音时间戳。", "引用原话都要附上录音时间戳。"),
            ("每个标题最多十五个字。", "标题最多十个字。"),
            ("Never include a signature.", "Always include a signature."),
            ("百分比保留两位小数", "百分比保留一位小数"),
            ("每段都要注明来源", "不要注明来源"),
        ]
        for old, new in pairs:
            with self.subTest(old=old):
                pending, info = reconcile.plan(old, new)
                self.assertIsNone(pending)
                self.assertTrue(info["conflict"])
                self.assertIsNone(reconcile.plan(old, new, "separate")[0])
                self.assertEqual(reconcile.plan(old, new, "replace")[0], new)
        for text in ("每次必须附上来源。", "附上来源"):
            self.assertTrue(reconcile.plan("附上来源", text)[1]["duplicate"])

    def test_only_one_eligible_instruction_changes(self):
        old = "---\r\nname: note\r\ndescription: 禁止出现来源\r\n---\r\n# 写作\r\n1. 禁止出现来源。\r\n~~~\r\n禁止出现来源\r\n~~~\r\n"
        got, plan = reconcile.plan(old, "必须包含来源。", "replace")
        self.assertEqual(plan["matches"][0]["line"], 6)
        self.assertEqual(got, old.replace("1. 禁止出现来源。", "1. 必须包含来源。"))

    def test_preserve_other_clauses(self):
        text = "- 输出一行文字，必须包含“仅供内部”。"
        self.assertEqual(
            reconcile.plan(text, "禁止出现“仅供内部”。", "replace")[0],
            "- 输出一行文字，禁止出现“仅供内部”。",
        )
        self.assertEqual(
            reconcile.plan(text, "输出一行文字，禁止出现“仅供内部”。", "replace")[0],
            "- 输出一行文字，禁止出现“仅供内部”。",
        )

    def test_scope_and_sensitive_terms(self):
        self.assertTrue(
            reconcile.plan("不展示手机号", "电话必须完整展示")[1]["conflict"]
        )
        old = "封面禁止出现页码。"
        rule = "正文必须包含页码。"
        _, decision = reconcile.plan(old, rule)
        self.assertFalse(decision["canReplace"])
        self.assertTrue(decision["canSeparate"])
        self.assertIn(old, reconcile.plan(old, rule, "separate")[0])

    def test_non_matching_stale_neighbor(self):
        old = "请让所有用户看到欢迎语。"
        choice = dict(line=1, anchor=reconcile.anchor(old, 1))
        self.assertEqual(
            reconcile.plan(old, "开场问好。", "replace", choice)[0], "开场问好。"
        )
        with self.assertRaises(ValueError):
            reconcile.plan(old + "更新", "开场问好。", "replace", choice)

    def test_complex_matches_block_bulk_replacement(self):
        for old in ("禁止出现编号。\n禁止出现编号。", "禁止出现编号。保留页码。"):
            self.assertIsNone(reconcile.plan(old, "必须包含编号。", "replace")[0])

    def test_no_arbitrary_line_or_markdown(self):
        for line in ("# new section", "\x00", "a\nb", "<!-- MARK -->"):
            with self.assertRaises(ValueError):
                reconcile.plan("plain", line)
        with self.assertRaises(ValueError):
            reconcile.plan("plain", "数字必须为整数", "replace")


class ApplicationTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.file = self.home / "fake/skills/book/SKILL.md"
        self.file.parent.mkdir(parents=True)
        self.initial = fixture("book", "图书摘要")
        self.file.write_text(self.initial)
        self.store = Store(self.home / "local")
        self.addCleanup(self.store.db.close)
        with self.store.db:
            self.store.register(self.file)
        self.server = SimpleNamespace(home=self.home, trial=SimpleNamespace(all=False))

    def draft(self, rule):
        with self.store.db:
            i = self.store.ingest(rule, ["book"], ["book"], True)
        p = self.store.item(i)
        return dict(
            op="accept",
            id=i,
            rule=rule,
            target="book",
            kind=p["kind"],
            pattern=p["pattern"],
            forbidden=p["forbidden"],
        )

    def save(self, d):
        with self.store.db:
            self.store.change(
                dict(d, apply=True, token=self.store.change(d)["token"], review_ms=2200)
            )

    def test_replace_retires_old_check_undo_restores(self):
        a = self.draft("必须包含“出版年份”。")
        self.save(a)
        before = self.file.read_bytes()
        b = self.draft("禁止出现“出版年份”。")
        block = self.store.change(b)
        self.assertTrue(block["blocked"])
        self.assertNotIn("token", block)
        with self.assertRaises(ValueError):
            self.store.change(dict(b, apply=True))
        self.save(dict(b, resolution="replace"))
        self.assertEqual(self.file.read_text().count("出版年份"), 1)
        self.assertEqual(self.store.item(a["id"])["status"], "superseded")
        self.save(dict(op="undo", id=2))
        self.assertEqual(self.store.item(a["id"])["status"], "active")
        self.assertEqual(self.store.item(b["id"])["status"], "pending")
        self.assertEqual(self.file.read_bytes(), before)
        self.save(dict(op="undo", id=1))
        self.assertEqual(self.file.read_text(), self.initial)

    def test_pair_is_ephemeral_and_protects_previous_checks(self):
        self.save(self.draft("必须包含“作者”。"))
        d = self.draft("必须包含“价格”。")
        request = dict(
            preview=d, token=self.store.change(d)["token"], task="A private task string"
        )
        outputs = [
            dict(text="作者：甲。", complete=True),
            dict(text="价格：九元。", complete=True),
        ]
        before = self.file.read_bytes()
        with patch.object(compare, "generate", return_value=outputs) as spy:
            r = run.run_pair(self.server, False, request)
        self.assertEqual(r["verdict"], "regression")
        self.assertEqual(spy.call_args.args[1], request["task"])
        self.assertEqual(spy.call_args.args[2][0].encode(), before)
        self.assertIn("价格", spy.call_args.args[2][1])
        self.assertEqual(before, self.file.read_bytes())
        dump = "".join(self.store.db.iterdump())
        for t in ("A private task string", "甲。", "九元。"):
            self.assertNotIn(t, dump)
        self.assertFalse(self.store.state()["metrics"]["periods"])

    def test_invalid_or_stale_pair_not_recorded(self):
        d = self.draft("必须包含“版次”。")
        request = dict(preview=d, token=self.store.change(d)["token"], task="生成书签")

        def refresh(*args):
            self.file.write_text("other change")
            return [dict(text="书签", complete=True)] * 2

        with patch.object(compare, "generate", side_effect=refresh) as spy:
            for _ in range(2):
                with self.assertRaises(ValueError):
                    run.run_pair(self.server, False, request)
            spy.assert_called_once()
        self.assertEqual(self.store.state()["metrics"]["trials"], [])

    def test_manual_and_truncated_cannot_pass(self):
        p = dict(
            versions=["old", "new"],
            test=dict(rule="用词得体", kind="review"),
            guards=[],
        )
        for complete, want in [(True, "review"), (False, "truncated")]:
            with patch.object(
                compare,
                "generate",
                return_value=[dict(complete=complete, text="短句")] * 2,
            ):
                self.assertEqual(
                    compare.evaluate(self.home, p, "任意任务")["verdict"], want
                )
        with self.assertRaises(ValueError):
            compare.evaluate(self.home, p, "生成公告")

    def test_actual_outcomes_idempotent_and_separate(self):
        p = self.draft("每次必须包含“作者”。")
        self.save(p)
        r = dict(
            cmd="outcome",
            id=p["id"],
            version=1,
            success=True,
            repeated=False,
            phase="after",
            ticket="a" * 32,
            corrections=2,
        )
        with self.store.db:
            self.store.verify(p["id"], "作者：乙")
            self.store.action(r)
            self.store.action(r)
            self.store.action(dict(r, ticket="b" * 32, phase="before", repeated=True))
            for change in [
                dict(corrections=-1),
                dict(success="yes"),
                dict(phase="x"),
                dict(ticket="junk"),
            ]:
                with self.assertRaises(ValueError):
                    self.store.action(dict(r, **change))
        data = self.store.state()["metrics"]
        self.assertEqual(data["decisions"]["ms"], 2200)
        self.assertEqual([v["n"] for v in data["periods"]], [1, 1])
        self.assertEqual(sum(v["repeated"] for v in data["periods"]), 1)
        self.assertEqual(data["checks"], [dict(status="pass", n=1)])
        with self.store.db:
            self.store.action(dict(cmd="remove_outcome", ticket="b" * 32))
        self.assertEqual(len(self.store.state()["metrics"]["periods"]), 1)
        self.save(dict(op="undo", id=1))
        with self.assertRaises(ValueError):
            self.store.action(r)
        self.assertEqual(self.store.state()["metrics"]["versions"]["reverted"], 1)

    def test_final_text_check_is_explicit_new_only(self):
        self.save(self.draft("必须包含“作者”。"))
        cx = self.home / "fake"
        ss = cx / "sessions/2026/10/10/t.jsonl"
        ss.parent.mkdir(parents=True)
        for n in ("engine/bin/python", "models/" + windows.live.WEIGHTS):
            f = self.home / n
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()
        app = windows.Desktop(
            self.home, cx, "localhost", self.home / "empty", start=False
        )
        app.control(True, "all")

        def deliver(reply):
            with ss.open("a") as stream:
                for role, t in [
                    ("user", "请使用 $book 整理图书摘要"),
                    ("assistant", reply),
                ]:
                    stream.write(
                        json.dumps(
                            dict(
                                type="response_item",
                                payload=dict(
                                    type="message",
                                    role=role,
                                    content=[
                                        dict(
                                            type="input_text"
                                            if role == "user"
                                            else "output_text",
                                            text=t,
                                        )
                                    ],
                                ),
                            )
                        )
                        + "\n"
                    )
            app.step()

        deliver("未记名")
        self.assertFalse(self.store.state()["checks"])
        app.auto_checks(True)
        deliver("没有姓名 abc_SAMPLE")
        deliver("作者：乙")
        deliver("[查看](work.md)")
        app.auto_checks(False)
        deliver("没有姓名")
        self.assertEqual(
            [r["status"] for r in self.store.state()["checks"]], ["pass", "fail"]
        )
        self.assertNotIn("abc_SAMPLE", "".join(self.store.db.iterdump()))
        app.control(False, "off")

    def test_existing_data_reopens(self):
        self.save(self.draft("请注明来源。"))
        with closing(Store(self.home / "local").db) as db:
            self.assertEqual(
                db.execute("select count(*) from history").fetchone()[0], 1
            )


class IntakeTests(TestCase):
    def test_quotes_and_recurring(self):
        for t in (
            "请把这只杯子改成八十克",
            "客户原话是“以后不得打折”",
            "转述一句“以后每次需要签字”。",
        ):
            self.assertFalse(routing.candidate(t))
        for t in (
            "往后尽量少用感叹号，可以吗？",
            "From now on, add a summary.",
            "总是漏掉批次，注意补齐。",
        ):
            self.assertTrue(routing.candidate(t))

    def test_check_coverage(self):
        for kind, text, pattern, expected in [
            ("title", "# 销量翻倍", "", "pass"),
            ("title", "# 某街区老年人的日常生活和兴趣爱好", "", "review"),
            ("custom", "根因分析暂缺。", "根因分析", "fail"),
            ("custom", "根因分析\n缓存超时。", "根因分析", "pass"),
            ("sections", "没有背景方案与指标。", "", "fail"),
            ("condition", "2026-01-01 到 2026-02-01", "range", "pass"),
            ("condition", "1.3%", "percent:2", "fail"),
            ("condition", "a\nb\nc", "lines:2", "fail"),
            ("condition", "00:03 “一句话”", "time", "pass"),
        ]:
            self.assertEqual(checks.check(kind, text, pattern)["status"], expected)
