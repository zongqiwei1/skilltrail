"""Artifact inspectors. No uploaded HTML, macros, or scripts are executed."""

import csv
import io
import re
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET

MAX = 4 * 1024 * 1024
SAMPLES = {
    "decimal": [
        (
            "百分比与金额",
            "指标,值\n留存率,22.4%\n收入,189.36",
            "指标,值\n留存率,22.40%\n收入,189",
        ),
        ("原本合规的首行", "访问,1234\n新增,91", "访问,1234\n新增,91"),
    ],
    "title": [
        (
            "业务汇报页",
            "# 市场分析\n# 用户增长",
            "# 搜索带来的新增用户增长了 18%\n# 复访下降集中在新用户",
        ),
        ("含明确结论的标题", "# 收入上涨主要来自订阅", "# 收入上涨主要来自订阅"),
    ],
    "viewport": [
        (
            "窄屏页面",
            '<main style="width:960px">Intro</main>',
            '<meta name="viewport" content="width=device-width"><main style="width:100%">Intro</main>',
        ),
        (
            "流式容器",
            '<meta name="viewport" content="width=device-width"><div style="max-width:820px">',
            '<meta name="viewport" content="width=device-width"><div style="max-width:820px">',
        ),
    ],
    "sections": [
        (
            "需求文档",
            "# 背景\n# 方案",
            "# 背景\n用户报名困难\n# 方案\n减少步骤\n# 效果指标\n完成率",
        )
    ],
}


def result(status, detail):
    return {"status": status, "detail": detail}


class Layout(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = False
        self.css = []
        self.style = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and (attrs.get("name") or "").lower() == "viewport":
            self.meta = bool(
                re.search(r"width\s*=\s*device-width", attrs.get("content") or "", re.I)
            )
        if tag == "style":
            self.style = True
        self.css.append(attrs.get("style") or "")

    def handle_endtag(self, tag):
        if tag == "style":
            self.style = False

    def handle_data(self, data):
        if self.style:
            self.css.append(data)


def ppt_titles(data):
    titles = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = [
            f
            for f in z.infolist()
            if re.fullmatch(r"ppt/slides/slide\d+\.xml", f.filename)
        ]
        if len(files) > 300 or sum(f.file_size for f in files) > 8 * MAX:
            raise ValueError("幻灯片超出限制")
        for f in sorted(
            files, key=lambda f: int(re.search(r"\d+", f.filename).group())
        ):
            raw = z.read(f)
            if b"<!DOCTYPE" in raw.upper():
                raise ValueError("不支持的 XML")
            root = ET.fromstring(raw)
            for shape in root.findall(".//{*}sp"):
                ph = shape.find(".//{*}ph")
                if ph is not None and ph.get("type") == "title":
                    title = "".join(t.text or "" for t in shape.findall(".//{*}t"))
                    if title:
                        titles.append(title)
    return "\n".join("# " + x for x in titles)


def check(kind, data, pattern="", forbidden=False):
    if isinstance(data, bytes):
        if len(data) > MAX:
            raise ValueError("文件不能超过 4 MB")
        try:
            data = (
                ppt_titles(data)
                if kind == "title" and data.startswith(b"PK")
                else data.decode("utf-8-sig")
            )
        except (
            UnicodeError,
            ValueError,
            zipfile.BadZipFile,
            RuntimeError,
            ET.ParseError,
            NotImplementedError,
            OSError,
        ) as e:
            raise ValueError("请使用 UTF-8 文本或标准 PPTX 文件") from e
    if len(data) > MAX:
        raise ValueError("文本过长")
    if not data.strip():
        return result("review", "未找到可检查的内容")
    if kind == "condition":
        return check_condition(data, pattern)
    if kind == "custom":
        if not pattern.strip():
            return result("review", "请先配置必含或禁用文字")
        found = pattern in data
        if found and not forbidden:
            hits = [line for line in data.splitlines() if pattern in line]
            if hits and all(
                re.search(
                    r"(?:没有|未提供|缺少|缺失|暂缺|未写|未完成|尚未|不含|待补|待定|占位|暂无|待填写|未给出|省略|TODO|TBD)",
                    line,
                    re.I,
                )
                for line in hits
            ):
                return result("fail", "只在缺失说明或占位内容里发现指定文字")
            if (
                len(hits) == 1
                and re.fullmatch(r"\s*#{1,6}\s*" + re.escape(pattern) + r"\s*", hits[0])
                and not data.split(hits[0], 1)[1].strip()
            ):
                return result("review", "只发现空标题，请补充内容")
        return result(
            "pass" if found != forbidden else "fail",
            ("已找到" if found else "未找到") + "指定文字",
        )
    if kind == "decimal":
        try:
            rows = list(csv.reader(io.StringIO(data), strict=True))
        except csv.Error:
            return result("review", "请使用两列 CSV，每行一个核心指标")
        if rows and len(rows[0]) > 1 and rows[0][1].lower() in ("值", "数值", "value"):
            rows = rows[1:]
        if not rows or len(rows) > 5 or any(len(r) != 2 for r in rows):
            return result("review", "仅检查 1–5 个首行指标，格式为 指标,值")
        wrong = []
        for key, x in rows:
            x = x.strip().replace("％", "%")
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?%?", x):
                return result("review", "存在非标准数字，请人工确认单位与缺值")
            if not re.fullmatch(r"[+-]?\d+(?:\.\d{2}%)?", x):
                wrong.append(key[:25])
        return (
            result("fail", "格式不符 → " + "、".join(wrong))
            if wrong
            else result("pass", "首行展示精度符合要求，未核算原始值")
        )
    if kind == "viewport":
        doc = Layout()
        doc.feed(data)
        if not doc.meta:
            return result("fail", "缺少 width=device-width 的 viewport 设置")
        widths = [
            int(x)
            for x in re.findall(
                r"(?:^|[;{])\s*(?:min-)?width\s*:\s*(\d{1,6})px",
                "\n;".join(doc.css),
                re.I,
            )
        ]
        if any(x > 390 for x in widths):
            return result("review", "存在大于 390px 的固定宽度，请在手机浏览器检查")
        return result("pass", "静态检查通过，仍须实测外部样式、遮挡与换行")
    if kind == "title":
        titles = [
            s.strip()
            for s in re.findall(r"^#{1,3}\s+(.+)", data, re.M)
            if s.strip() not in ("目录", "封面", "Contents")
        ]
        if not titles:
            return result("review", "请使用 Markdown 标题或含标题占位符的 PPTX")
        weak = [
            s
            for s in titles
            if re.search(r"(?:分析|概述|情况|总结|复盘|回顾|报告|研究|现状)$", s)
            or not re.search(
                r"增(?:长|加|幅|多|至)|上(?:涨|升)|下(?:滑|降|跌)|改善|回落|翻[了两三四五]?倍|减少|提升|降低|集中|来自|超过|跌破|超出|达到|主要|持平|拉动|占比?.{0,4}\d|[+−-]\d+%|doubled|increased|fell|grew",
                s,
                re.I,
            )
        ]
        if weak:
            return result("review", f"{len(weak)} 个标题可能只写了主题，请人工判断")
        return result("pass", "标题含结论线索，事实与逻辑仍需人工核对")
    if kind == "sections":
        meaningful = "\n".join(
            s
            for s in data.splitlines()
            if not re.search("没有|未提供|暂缺|待定|待补|缺少|占位", s)
        )
        lack = [name for name in ("背景", "方案", "指标") if name not in meaningful]
        return (
            result("fail", "未找到 " + "、".join(lack))
            if lack
            else result("review", "只有标题或内容过短，请确认各节已填写")
            if len(re.sub(r"[#\s]", "", meaningful)) < 14
            else result("pass", "三个关键词齐全，不代表内容完整")
        )
    return result("review", "主观规则，需要人工复核")


def replay(kind):
    return [
        dict(name=n, before=check(kind, a), after=check(kind, b), bad=a, good=b)
        for n, a, b in SAMPLES.get(kind, [])
    ]


def quantity(raw):
    if raw.isdigit():
        return int(raw)
    raw = raw.strip().replace("两", "二")
    digits = "零一二三四五六七八九"
    if "十" in raw:
        a, b = raw.split("十", 1)
        if len(a) < 2 and len(b) < 2 and a in digits and b in digits:
            return (digits.index(a) if a else 1) * 10 + (digits.index(b) if b else 0)
    if len(raw) == 1 and raw in digits:
        return digits.index(raw)
    return dict(one=1, two=2, three=3, four=4, five=5).get(raw.lower())


def condition(rule):
    """Return a fixed check ID. Never evaluate user-supplied expressions."""
    match = re.search(
        r"(?:最多|不能超过|不得超过|控制在|不超过|within |at most |no more than |limit to )\s*(\d{1,3}|[一二两三四五六七八九十]{1,3}|one|two|three|four|five)\s*(行|lines?\b|个?汉字|个?字符|字)",
        rule,
        re.I,
    )
    if match:
        n = quantity(match[1])
        if n:
            return (
                ("lines" if re.match("行|line", match[2], re.I) else "chars")
                + ":"
                + str(n)
            )
    if re.search(r"禁止|不得|不要|别|不能|无需|不必|never|do not", rule, re.I):
        return ""
    if re.search("时间戳|分秒|几分第?几秒|time ?stamp", rule, re.I):
        return "time"
    if re.search("年月日|日期格式|日期范围|对比周期|起止日期|起止时间", rule):
        return "range" if re.search("范围|对比|起止", rule) else "date"
    if re.search("标注来源|注明来源|说明来源|标明来源|注明出处", rule):
        return "source"
    if re.search(r"百分(?:比|数|率)", rule):
        m = re.search(r"([零一二两三四五六\d])位小数", rule)
        if m:
            return "percent:" + str(quantity(m[1]))
    return ""


def check_condition(data, code):
    lines = [s.strip() for s in data.splitlines() if s.strip()]
    valid = re.fullmatch("(lines|chars|percent):([0-9]{1,3})", code)
    if valid:
        n = int(valid[2])
        if valid[1] == "lines":
            return result(
                "pass" if len(lines) <= n else "fail",
                f"共 {len(lines)} 个非空行，限 {n} 行。请按单条内容检查",
            )
        if valid[1] == "chars":
            greatest = max(map(len, lines))
            return result(
                "pass" if greatest <= n else "fail",
                f"最长一行 {greatest} 个字符，限 {n} 个。按可见文本粗查",
            )
        vals = re.findall(r"\d+(?:\.\d+)?\s*[%％]", data)
        if not vals:
            return result("review", "未识别百分数，需确认适用范围")
        ok = all(
            len(v.split(".")[1].rstrip("%％ ")) == n if "." in v else n == 0
            for v in vals
        )
        return result(
            "pass" if ok else "fail",
            f"检查到 {len(vals)} 个百分数，要求保留 {n} 位小数",
        )
    dates = re.findall(r"(?<!\d)(?:\d{4}[年./-])?\d{1,2}[月./-]\d{1,2}日?(?!\d)", data)
    if code in ("range", "date"):
        if not dates:
            return result("fail", "没有找到可辨认的日期")
        if code == "range" and len(set(dates)) < 2:
            return result("review", "未发现两个不同日期，需核对起止范围")
        if code == "date" and not all(re.match(r"\d{4}[年./-]", d) for d in dates):
            return result("review", "部分日期缺年份")
        return result("pass", "已发现日期标记，请核对范围与数据对应关系")
    if code == "time":
        marks = re.findall(
            r"(?<!\d)(?:\d{1,2}:)?\d{1,3}:[0-5]\d(?!\d)|\d+分\d+秒", data
        )
        if not marks:
            return result("fail", "未发现分秒时间戳")
        quotes = [s for s in lines if re.search("[“「]|^>", s)]
        if any(not re.search(r"\d+:[0-5]\d|\d+分\d+秒", s) for s in quotes):
            return result("review", "部分引文所在行未找到时间戳")
        return result("pass", "检测到时间戳，具体对应原文需复核")
    if code == "source":
        if not re.search(r"来源|出处|https?://|参考资料", data):
            return result("fail", "缺少来源标记")
        return result("review", "检测到来源标记，请核实是否真实、与引用一一对应")
    return result("review", "未识别可验证条件，请人工复核")
