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
    "sections": [("需求文档", "# 背景\n# 方案", "# 背景\n# 方案\n# 效果指标")],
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
    if kind == "custom":
        if not pattern.strip():
            return result("review", "请先配置必含或禁用文字")
        found = pattern in data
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
            if len(s) < 7
            or re.fullmatch(r".{0,10}(?:分析|概述|情况|总结|复盘|回顾)", s)
        ]
        if weak:
            return result("review", f"{len(weak)} 个标题可能只写了主题，请人工判断")
        return result("pass", "未发现明显的短主题标题，结论真实性需人工判断")
    if kind == "sections":
        lack = [name for name in ("背景", "方案", "指标") if name not in data]
        return (
            result("fail", "未找到 " + "、".join(lack))
            if lack
            else result("pass", "三个关键词齐全，不代表内容完整")
        )
    return result("review", "主观规则，需要人工复核")


def replay(kind):
    return [
        dict(name=n, before=check(kind, a), after=check(kind, b), bad=a, good=b)
        for n, a, b in SAMPLES.get(kind, [])
    ]
