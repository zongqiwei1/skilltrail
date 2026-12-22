import base64
import json
from pathlib import Path
import re
import sqlite3
import time

from .analysis import classify, scrub, PRESETS, model_review
from .checks import check, replay
from . import versions as v

SCHEMA = """
CREATE TABLE IF NOT EXISTS skill(
 name TEXT PRIMARY KEY, path TEXT UNIQUE, description TEXT, base TEXT, source TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS proposal(
 id INTEGER PRIMARY KEY, title TEXT, target TEXT, quote TEXT, rule TEXT, kind TEXT,
 basis TEXT, engine TEXT, status TEXT DEFAULT 'pending', pattern TEXT DEFAULT '',
 forbidden INTEGER DEFAULT 0, seen INTEGER DEFAULT 1, created INTEGER
);
CREATE TABLE IF NOT EXISTS history(
 id INTEGER PRIMARY KEY, name TEXT, title TEXT, before TEXT, after TEXT,
 prevbase TEXT, prevsource TEXT, proposal INTEGER, reverted INTEGER DEFAULT 0, created INTEGER
);
CREATE TABLE IF NOT EXISTS evaluation(
 id INTEGER PRIMARY KEY, proposal INTEGER, name TEXT, status TEXT, detail TEXT, created INTEGER
);
CREATE TABLE IF NOT EXISTS context(
 session TEXT PRIMARY KEY, names TEXT, updated INTEGER
);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
"""

# Synthetic examples only. No copied workspaces, production reports or chat history.
EXAMPLES = [
    (
        "field-notes",
        "徒步简报 · 演示文稿",
        "为户外俱乐部制作图文汇报。",
        "以后的 PPT 标题请写出调查结论，别只写活动主题。",
    ),
    (
        "summit-stats",
        "营地数据 · 指标摘要",
        "汇总营地活动的报名数据。",
        "核心统计区的百分比应该保留两位小数，队伍数量显示整数。",
    ),
    (
        "trail-web",
        "路线主页 · 前端开发",
        "生成自适应路线网页。",
        "请改一下路线卡片，手机端不能再出现横向滚动。",
    ),
    (
        "gear-spec",
        "装备清单 · 需求文档",
        "编写装备管理需求文档。",
        "以后需求文档需要写清业务背景和效果指标。",
    ),
]


def now():
    return int(time.time())


def fixture(name, desc):
    return f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n使用公开的虚构示例完成任务。\n"


class Store:
    def __init__(self, root, demo=False):
        self.root = Path(root).resolve()
        self.root.mkdir(exist_ok=True, parents=True, mode=0o700)
        self.demo = demo
        self.db = sqlite3.connect(self.root / "trail.sqlite", timeout=5)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if demo and not self.setting("initialized"):
            with self.db:
                for name, desc, detail, text in EXAMPLES:
                    path = self.root / "sandbox" / name / "SKILL.md"
                    path.parent.mkdir(exist_ok=True, parents=True)
                    if not path.exists():
                        path.write_text(fixture(name, detail), encoding="utf-8")
                    self.register(path, desc)
                    self.ingest(text, [name])
                self.set("initialized", "yes")

    def rows(self, sql, *args):
        return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql, *args):
        rows = self.rows(sql, *args)
        if not rows:
            raise ValueError("记录不存在，请刷新")
        return rows[0]

    def setting(self, k):
        rows = self.rows("SELECT v FROM settings WHERE k=?", k)
        return rows[0]["v"] if rows else ""

    def set(self, k, val):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, val))

    def catalog(self):
        return self.rows("SELECT name,description,source FROM skill ORDER BY name")

    def register(self, path, description="", *, alias=None):
        path = Path(path).absolute()
        if path.name != "SKILL.md" or path.resolve() != path or not path.parent.name:
            raise ValueError("请选择非链接的 SKILL.md")
        data = v.read(path)
        name = alias or path.parent.name
        if not description:
            m = re.search(r"^description:\s*(.+)$", data, re.M)
            description = m[1][:130] if m else name
        taken = self.rows("SELECT path FROM skill WHERE name=?", name)
        if taken and taken[0]["path"] != str(path):
            raise ValueError("存在同名 Skill，请先核对目录")
        self.db.execute(
            "INSERT OR IGNORE INTO skill(name,path,description,base) VALUES(?,?,?,?)",
            (name, str(path), description, data.partition(v.MARK)[0]),
        )

    def ingest(self, text, used=(), explicit=(), manual=False, allowed=None):
        p = classify(
            text,
            [s for s in self.catalog() if allowed is None or s["name"] in allowed],
            used,
            explicit,
        )
        if not p and manual and text.strip():
            p = dict(
                target=next(iter(used), ""),
                title="自定义经验",
                quote=scrub(text),
                rule=scrub(text),
                kind="review",
                engine="手动添加",
                basis="由你选择范围",
            )
        if not p:
            return None
        return self.save_candidate(p)

    def save_candidate(self, p):
        existing = self.rows(
            "SELECT * FROM proposal WHERE target=? AND rule=? AND status IN ('pending','active')",
            p["target"],
            p["rule"],
        )
        if existing:
            self.db.execute(
                "UPDATE proposal SET seen=seen+1 WHERE id=?", (existing[0]["id"],)
            )
            return existing[0]["id"]
        return self.db.execute(
            """INSERT INTO proposal(title,target,quote,rule,kind,basis,engine,created,pattern,forbidden)
          VALUES(:title,:target,:quote,:rule,:kind,:basis,:engine,:created,:pattern,:forbidden)""",
            dict({"pattern": "", "forbidden": 0}, **p, created=now()),
        ).lastrowid

    def item(self, i):
        return self.one("SELECT * FROM proposal WHERE id=?", i)

    def getskill(self, name):
        return self.one("SELECT * FROM skill WHERE name=?", name)

    def state(self):
        return dict(
            skills=self.catalog(),
            demo=self.demo,
            proposals=self.rows("SELECT * FROM proposal ORDER BY created DESC,id"),
            history=self.rows(
                "SELECT id,name,title,proposal,reverted,created FROM history ORDER BY id DESC"
            ),
            checks=self.rows("SELECT * FROM evaluation ORDER BY id DESC LIMIT 100"),
            policy={k: x[2] for k, x in PRESETS.items()},
            project=self.setting("project"),
            enabled=json.loads(self.setting("enabled") or "[]"),
        )

    def build(self, d):
        op = d["op"]
        proposal = None
        history = None
        source = base = None
        if op == "accept":
            proposal = self.item(d["id"])
            if proposal["status"] != "pending":
                raise ValueError("该建议已处理")
            name = d["target"]
            kind = d["kind"]
            if kind not in PRESETS or (
                kind == "custom" and not d.get("pattern", "").strip()
            ):
                raise ValueError("需选择检查方式并补全检查文字")
            title = "加入规则 · " + proposal["title"]
        elif op == "upgrade":
            name = d["target"]
            source = "example" if self.demo else d["source"].strip()
            title = "合并上游 SKILL.md"
        elif op == "undo":
            history = self.one(
                "SELECT * FROM history WHERE id=? AND reverted=0", d["id"]
            )
            name = history["name"]
            title = "撤回 · " + history["title"]
        else:
            raise ValueError("不支持的操作")
        s = self.getskill(name)
        old = v.read(s["path"])
        if proposal:
            new = v.patch(old, d["rule"])
        elif history:
            if old != history["after"]:
                raise ValueError("目标后来有修改，请先撤回后续版本或手动核对")
            new = history["before"]
            base = history["prevbase"]
            source = history["prevsource"]
        else:
            base = (
                (
                    fixture(name, dict((x[0], x[2]) for x in EXAMPLES)[name])
                    + "\n交付时附上所用素材清单。\n"
                )
                if self.demo
                else v.upstream(source)
            )
            new = v.merge(s["base"], old, base)
        token = v.digest(
            json.dumps(
                [
                    old,
                    new,
                    op,
                    d.get("id"),
                    d.get("kind"),
                    d.get("pattern"),
                    d.get("forbidden"),
                    source,
                    name,
                ],
                ensure_ascii=False,
            )
        )
        return (
            dict(
                token=token,
                diff=v.diff(old, new),
                name=name,
                title=title,
                samples=replay(d.get("kind", "")),
            ),
            s,
            old,
            new,
            proposal,
            history,
            base,
            source,
        )

    def change(self, d):
        preview, s, old, new, p, h, base, source = self.build(d)
        if not d.get("apply"):
            return preview
        if d.get("token") != preview["token"]:
            raise ValueError("预览已变化，请重新核对")
        # Record the change in the same transaction as the approval.
        if h:
            self.db.execute("UPDATE history SET reverted=1 WHERE id=?", (h["id"],))
            if h["proposal"]:
                self.db.execute(
                    "UPDATE proposal SET status='pending' WHERE id=?", (h["proposal"],)
                )
        else:
            self.db.execute(
                """INSERT INTO history(name,title,before,after,prevbase,prevsource,proposal,created)
            VALUES(?,?,?,?,?,?,?,?)""",
                (
                    s["name"],
                    preview["title"],
                    old,
                    new,
                    s["base"],
                    s["source"],
                    p["id"] if p else None,
                    now(),
                ),
            )
        if base is not None:
            self.db.execute(
                "UPDATE skill SET base=?,source=? WHERE name=?",
                (base, source, s["name"]),
            )
        if p:
            self.db.execute(
                "UPDATE proposal SET status='active',target=?,rule=?,kind=?,pattern=?,forbidden=? WHERE id=?",
                (
                    s["name"],
                    d["rule"].strip(),
                    d["kind"],
                    d.get("pattern", "").strip(),
                    int(bool(d.get("forbidden"))),
                    p["id"],
                ),
            )
        v.replace(Path(s["path"]), old, new)
        try:
            self.db.commit()
        except sqlite3.Error:
            v.replace(Path(s["path"]), new, old)
            raise
        return {"saved": True}

    def verify(self, i, data):
        p = self.item(i)
        result = check(p["kind"], data, p["pattern"], p["forbidden"])
        if p["status"] == "active":
            self.db.execute(
                "INSERT INTO evaluation(proposal,name,status,detail,created) VALUES(?,?,?,?,?)",
                (i, p["target"], result["status"], result["detail"], now()),
            )
        return result

    def action(self, d):
        cmd = d["cmd"]
        i = d.get("id")
        if cmd == "change":
            return self.change(d)
        if cmd == "ingest":
            names = [d["target"]] if d.get("target") else []
            if names:
                self.getskill(names[0])
            return {"id": self.ingest(d["text"], names, names, manual=True)}
        if cmd in ("ignore", "restore"):
            to, old = (
                ("ignored", "pending") if cmd == "ignore" else ("pending", "ignored")
            )
            self.db.execute(
                "UPDATE proposal SET status=? WHERE id=? AND status=?", (to, i, old)
            )
        elif cmd == "model":
            return model_review(
                self.item(i), [s["name"] for s in self.catalog()], d["model"]
            )
        elif cmd == "verify":
            return self.verify(i, base64.b64decode(d["data"], validate=True))
        elif cmd == "samples":
            return {"rows": replay(d["kind"])}
        elif cmd == "diff":
            h = self.one("SELECT * FROM history WHERE id=?", i)
            return {"diff": v.diff(h["before"], h["after"])}
        else:
            raise ValueError("请求不存在")
        return {"ok": True}
