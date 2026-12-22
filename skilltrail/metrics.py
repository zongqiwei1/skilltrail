"""Separate user-reported tasks from checker events and local model experiments."""

import time
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS superseded(
    history INTEGER NOT NULL, proposal INTEGER NOT NULL, PRIMARY KEY(history,proposal)
);
CREATE TABLE IF NOT EXISTS decisions(
    id INTEGER PRIMARY KEY, proposal INTEGER, disposition TEXT, millis INTEGER, created INTEGER
);
CREATE TABLE IF NOT EXISTS outcomes(
    ticket TEXT PRIMARY KEY, history INTEGER NOT NULL, phase TEXT NOT NULL,
    success INTEGER NOT NULL, repeated INTEGER NOT NULL, corrections INTEGER NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS trials(
    id INTEGER PRIMARY KEY, proposal INTEGER, version TEXT, verdict TEXT, regressions INTEGER, created INTEGER
);
CREATE INDEX IF NOT EXISTS outcomes_history ON outcomes(history);
"""


def decision(store, ident, action, d):
    elapsed = d.get("review_ms")
    if type(elapsed) is not int or not 1 <= elapsed <= 3600000:
        elapsed = None
    store.db.execute(
        "INSERT INTO decisions(proposal,disposition,millis,created) VALUES(?,?,?,?)",
        (ident, action, elapsed, int(time.time())),
    )


def record(store, d):
    h = store.one(
        "SELECT * FROM history WHERE id=? AND reverted=0 AND proposal IS NOT NULL",
        d["version"],
    )
    p = store.item(h["proposal"])
    if p["status"] != "active" or p["id"] != d["id"]:
        raise ValueError("规则已变化，请刷新")
    if not re.fullmatch(r"[a-f0-9]{32}", d["ticket"]):
        raise ValueError("需要独立的任务编号")
    if (
        d["phase"] not in ("before", "after")
        or type(d["success"]) is not bool
        or type(d["repeated"]) is not bool
        or type(d["corrections"]) is not int
        or not 0 <= d["corrections"] <= 999
    ):
        raise ValueError("请填写适用任务的实际结果")
    store.db.execute(
        "INSERT OR IGNORE INTO outcomes VALUES(?,?,?,?,?,?,?)",
        (
            d["ticket"],
            h["id"],
            d["phase"],
            d["success"],
            d["repeated"],
            d["corrections"],
            int(time.time()),
        ),
    )
    return {"saved": True}


def summary(store):
    decisions = store.one("""SELECT COUNT(*) n, COALESCE(SUM(disposition='accept'),0) adopted,
       COUNT(millis) timed, SUM(millis) ms FROM decisions""")
    versions = store.one(
        """SELECT COUNT(*) n,COALESCE(SUM(reverted),0) reverted FROM history WHERE proposal IS NOT NULL"""
    )
    periods = store.rows("""SELECT o.history, h.proposal,h.title label,o.phase,COUNT(*) n,SUM(success) success,
       SUM(repeated) repeated,SUM(corrections) corrections FROM outcomes o
       JOIN history h ON h.id=o.history GROUP BY o.history,o.phase ORDER BY o.history DESC""")
    latest = store.rows("SELECT rowid, * FROM outcomes ORDER BY rowid DESC LIMIT 1")
    trials = store.rows("SELECT verdict,COUNT(*) n FROM trials GROUP BY verdict")
    checks = store.rows("SELECT status,COUNT(*) n FROM evaluation GROUP BY status")
    return dict(
        decisions=decisions,
        versions=versions,
        periods=periods,
        last=latest[0] if latest else None,
        trials=trials,
        checks=checks,
    )
