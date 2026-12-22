"""Opt-in local trial for a single existing Codex thread. No transcript backfill."""

from contextlib import closing
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from .analysis import ONCE, scrub
from .store import Store
from .versions import read, replace

WEIGHTS = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
LABEL = "Qwen2.5 1.5B · 离线"
AREA = re.compile(
    r"小程序|复盘|周报|图表|图旁|留存|折线|曲线|漏斗|访问|报告|日均|分[母子]|收入|广告|付费|活跃|用户数|渠道|转化|缺数|补数|缺失|占比|总览|流量|环比|指标|小数|数值|统计|人均|精度|数据表|柱状|排行|归因|变现|样本|次日|周数据|业务结论|曝光|配色|底稿|卡片|坐标轴|单位|趋势|热力图|跳转|分组|UV|eCPM|百分|明细|结论区|页面路径|图例|打开次数|单周|数据分析|mini-program",
    re.I,
)
HINT = re.compile(
    r"以后|每次|下次|下回|往后|统一|改[成为]|应该|不能|不应该|不对|错了|保留|不要|加上|调整|必须|应该|忘了|漏掉|漏了|记住|不许|全都|都要|始终|固定|请把|别再|标明|标注|标出|注明|说清|写明|写上|得有|一律|需[要把将]|不得|改一下|优先|至少|先.{1,20}再|更正|强制|默认|必须|要写|改下|希望|缺少|补上|别把|说过|太[小浅深大粗]|显示|换成|搞反|注意|请在|不要再|加一|改到|单独列|务必|不该|always|never",
    re.I,
)
META = re.compile(
    r"测试一下.*能否|能不能识别|上传到 ?github|自动识别|接入.{0,8}模型|识别到了|能否识别|收到提醒|怎么使用|测试连接|GitHub|SkillTrail|当前会话|确认更新|工具怎么",
    re.I,
)
TEMP = re.compile(
    r"这次.{0,12}(?:就|只|先|暂|删|改)|只.{0,6}本周|只针对|仅这|仅本|仅限|不要记|无需保留|不[用要]写入|这回先|这份就|只改|不用记|不必保留|不保存|别保存|先别改|仅适用|本次.{0,8}(?:不用|不要|删掉|就|只)|先别"
)
DURABLE = re.compile(
    r"今后|以后|每次|往后|始终|一律|默认|每周|所有.+都|每份|统一|下次|必须|长期|每张|每个"
)
QUESTION = re.compile(r"为什么|是不是|会不会|有没有|能不能|能否|是否|[?？]\s*$")
MODEL_LOCK = threading.Lock()


def message(row):
    if row.get("type") != "response_item":
        return ""
    p = row.get("payload", {})
    if p.get("role") != "user" or p.get("type") != "message":
        return ""
    text = "\n".join(
        x["text"]
        for x in p.get("content", [])
        if x.get("type") == "input_text" and isinstance(x.get("text"), str)
    ).strip()
    if text.startswith("<send_user_message_question_reply>"):
        try:
            body = (
                text.split(">", 1)[1]
                .split("</send_user_message_question_reply>")[0]
                .strip()
            )
            return "\n".join(str(x["answer"]) for x in json.loads(body))
        except (ValueError, KeyError, TypeError):
            return ""
    if "## My request:" in text:
        text = text.rsplit("## My request:", 1)[1].strip()
    if text.startswith(
        (
            "<environment_context>",
            "<permissions",
            "<turn_aborted>",
            "<app-context>",
            "# AGENTS.md",
        )
    ):
        return ""
    return text


def candidate(text):
    if (
        not 3 <= len(text) <= 480
        or not AREA.search(text)
        or not HINT.search(text)
        or META.search(text)
    ):
        return ""
    if (
        ONCE.search(text)
        or TEMP.search(text)
        or (QUESTION.search(text) and not DURABLE.search(text))
    ):
        return ""
    if re.search(
        r"今天|昨天|这个月|本月|这周|本周|上周|[\d]{1,2}月[\d]{1,2}日|\d{4}-\d\d-\d\d",
        text,
    ) and not DURABLE.search(text):
        return ""
    return scrub(text)


def evaluate(home, text, *, general=False, ranking=None):
    """No outbound request or logging. Only send bounded evidence over stdin."""
    mode = ["general"] if general else []
    if ranking:
        mode = ["rank"]
        text = json.dumps(
            dict(反馈=text, **ranking), ensure_ascii=False, separators=(",", ":")
        )
    with MODEL_LOCK:
        proc = subprocess.run(
            [
                str(home / "engine/bin/python"),
                "-IB",
                str(Path(__file__).with_name("infer.py")),
                str(home / "models" / WEIGHTS),
                *mode,
            ],
            input=text,
            encoding="utf-8",
            capture_output=True,
            timeout=70,
            check=True,
            cwd=home / "private",
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(Path.home()),
                "LANG": "en_US.UTF-8",
                "GGML_METAL_DEVICES": "0",
            },
        )
    answer = json.loads(proc.stdout)
    if not isinstance(answer, dict) or answer.get("decision") not in ("keep", "skip"):
        raise ValueError("模型输出未通过校验")
    if ranking and answer.get("pick") not in ["0", *ranking["候选"]]:
        raise ValueError("目标编号不在本次候选中")
    return answer


def suggest(text, answer, name):
    if not text or answer["decision"] != "keep":
        return None
    clean = " ".join(text.split())
    # A small model can lose a qualifier (e.g. a single channel becoming all channels).
    # Keep the actual instruction. Never use model-provided paths or executable code.
    rule = re.sub(r"^(?:以后|今后|往后)[，, ]*", "", clean).strip() or clean
    title = next(
        (
            title
            for rx, title in [
                ("留存|成熟批次", "留存口径与展示"),
                ("渠道|广告占比|跳转", "流量与渠道口径"),
                ("顶[部栏]|精度|小数|百分", "核心指标展示"),
                ("补数|缺失|缺数", "缺失数据处理"),
                ("漏斗|转化", "转化漏斗"),
                ("收入|金额", "收入展示"),
                ("图表|图例|折线|柱状", "图表展示规范"),
                ("结论|建议|摘要", "复盘结论与建议"),
            ]
            if re.search(rx, clean)
        ),
        "单周复盘要求",
    )
    match = re.search(
        r"(必须包含|不能包含|禁止出现|必须出现|不得出现|不可包含)[「“]([^」”]{1,100})[」”]",
        rule,
    )
    return dict(
        target=name,
        quote=text,
        rule=rule,
        title=title,
        kind="custom" if match else "review",
        pattern=match[2] if match else "",
        forbidden=int(bool(match and not match[1].startswith("必须"))),
        basis="当前会话 · 仅关联单周复盘，保留原意供你审核",
        engine=LABEL,
    )


def notify(origin, i):
    if sys.platform != "darwin":
        return
    page = "http://" + origin + "/?workspace=local&review=" + str(int(i))
    source = """on run argv
    try
        set action to display dialog "检测到小程序报告的长期要求。要查看建议吗？尚未更改 Skill。" with title "SkillTrail · 待审核" buttons {"稍后", "查看建议"} default button "查看建议" giving up after 60
        if not (gave up of action) and button returned of action is "查看建议" then open location (item 1 of argv)
    end try
end run"""
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", source, page],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=70,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def new_rows(stream):
    # Only inspect the message envelope for appended records. Skip long tool payloads.
    while True:
        before = stream.tell()
        raw = stream.readline(128 * 1024)
        if not raw:
            return
        oversize = False
        while len(raw) == 128 * 1024 and not raw.endswith(b"\n"):
            oversize = True
            raw = stream.readline(128 * 1024)
        if not raw.endswith(b"\n"):
            stream.seek(before)
            return
        if oversize or b'"user"' not in raw[:700]:
            continue
        try:
            text = message(json.loads(raw))
        except (ValueError, TypeError, AttributeError, KeyError):
            continue
        if text:
            yield text


class Trial:
    def __init__(self, home, origin, *, start=True):
        self.home, self.origin = home, origin
        self.file = home / "private" / "thread.json"
        self.lock = threading.RLock()
        self.config = None
        self.event = threading.Event()
        self.count = 0
        self.latest = 0
        self.epoch = 0
        self.status = "未连接"
        self.active = False
        self.n = 0
        if self.file.is_file():
            self.config = json.loads(read(self.file))
            self.path = Path(self.config["path"])
            self.name = self.config["name"]
            self.active = bool(self.config["active"])
            self.status = "正在连接" if self.active else "已暂停"
            if start:
                threading.Thread(target=self.run, daemon=True).start()

    def state(self):
        if self.config is None:
            return None
        with self.lock:
            return dict(
                active=self.active,
                status=self.status,
                name=self.name,
                engine=LABEL,
                events=self.n,
                reviewed=self.count,
                latest=self.latest,
            )

    def control(self, active):
        with self.lock:
            if self.config is None:
                raise ValueError("未配置此窗口")
            old = read(self.file)
            self.config["active"] = bool(active)
            replace(self.file, old, json.dumps(self.config, ensure_ascii=False))
            self.active = bool(active)
            self.epoch += 1
            self.status = "正在连接" if self.active else "已暂停"
            self.event.set()
            return self.state()

    def run(self):
        while True:
            if not self.active:
                self.event.wait(1)
                self.event.clear()
                continue
            try:
                with self.path.open("rb") as stream:
                    stream.seek(0, 2)
                    with self.lock:
                        if not self.active:
                            continue
                        epoch = self.epoch
                        self.status = "已连接"
                    while self.active and epoch == self.epoch:
                        if (
                            self.path.stat().st_ino != os.fstat(stream.fileno()).st_ino
                            or self.path.stat().st_size < stream.tell()
                        ):
                            break
                        for text in new_rows(stream):
                            if not self.active or epoch != self.epoch:
                                break
                            self.n += 1
                            self.handle(text, epoch)
                        self.event.wait(0.65)
                        self.event.clear()
            except (OSError, ValueError):
                self.status = "会话暂不可用"
                time.sleep(3)

    def handle(self, text, epoch):
        clean = candidate(text)
        if not clean:
            if self.active and epoch == self.epoch:
                self.status = "已连接"
            return
        self.status = "正在本机判断"
        try:
            answer = evaluate(self.home, clean)
            with self.lock:
                if not self.active or self.epoch != epoch:
                    return
                self.count += 1
                obj = suggest(clean, answer, self.name)
                if not obj:
                    self.status = "仅本次 · 未留存"
                    return
                store = Store(self.home / "local")
                with closing(store.db), store.db:
                    skill = store.getskill(self.name)
                    if obj["rule"] in read(skill["path"]):
                        self.status = "已有同样规则"
                        return
                    i = store.save_candidate(obj)
                    if store.item(i)["status"] != "pending":
                        self.status = "已采纳过"
                        return
                self.latest = i
                self.status = "有建议待确认"
                threading.Thread(
                    target=notify, args=(self.origin, i), daemon=True
                ).start()
        except Exception:
            if self.active and epoch == self.epoch:
                self.status = "推理失败 · 未写入"
