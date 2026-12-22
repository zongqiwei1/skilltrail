"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const icon = (n, w = 17) =>
  `<svg class="icon" width="${w}" height="${w}" aria-hidden="true"><use href="/icons.svg#${n}"/></svg>`;
const btn = (action, label, symbol, style = "", attrs = "") =>
  `<button type="button" data-act="${action}" class="${style}" ${attrs}>${symbol ? icon(symbol) : ""}${label}</button>`;
const dot = (text, cls = "") => `<span class="badge ${cls}">${text}</span>`;
const states = { pending: "待审核", active: "已采纳", ignored: "已忽略" };
const kinds = {
  title: ["Presentation", "汇报标题先表达结论", "violet"],
  decimal: ["FileChartColumn", "统一核心指标展示精度", "green"],
  viewport: ["Monitor", "避免窄屏页面横向溢出", "blue"],
  sections: ["FileText", "补齐需求文档的关键章节", "orange"],
  custom: ["Braces", "自定义检查", "blue"],
  condition: ["FileCheck", "可核对的工作要求", "green"],
  review: ["MessageSquareText", "新增工作偏好", "blue"],
};
const times = (t) =>
  new Date(t * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
const pages = {
  inbox: ["Inbox", "建议收件箱"],
  skills: ["Layers", "技能库"],
  tests: ["ShieldCheck", "质量检查"],
  log: ["History", "版本历史"],
  metrics: ["TrendingUp", "使用效果"],
};
const dlg = $("#dialog"),
  main = $("#main"),
  mobile = matchMedia("(max-width: 799px)"),
  reduce = matchMedia("(prefers-reduced-motion: reduce)");
const params = new URLSearchParams(location.search),
  groupKeys = Object.keys(states);
let workspace =
  params.get("workspace") === "local" ||
  localStorage.getItem("trail-space") === "local"
    ? "local"
    : "demo";
let link = params.has("review") ? Number(params.get("review")) : null;
let page = "inbox",
  group = "pending",
  state,
  detail = false,
  missing = false,
  signal = 0,
  curTest,
  logTarget;
let busy = false,
  writing = false,
  revision = 0,
  returnFocus,
  form,
  previewData,
  timer,
  pendingRead,
  recovering,
  composing = false;
const positions = {},
  drafts = new Map(),
  works = new Map();
const position = () =>
  (positions[workspace + group] ??= { id: null, scroll: 0, top: 0 });
const lookup = (id) => state?.proposals.find((p) => p.id === Number(id));
const current = () => lookup(position().id);
const records = (key) => state.proposals.filter((p) => p.status === key);
const space = () => (state.demo ? "演示空间" : "本机空间");
const pathOf = (name) =>
  esc(state.live?.locations?.[name] || name + "/SKILL.md").replaceAll(
    "/",
    " / ",
  );
const key = (id) => 'data-id="' + esc(id) + '"';
const button = (act, text, id, cls = "link", symbol = "") =>
  btn(act, text, symbol, cls, key(id));
const empty = (title, text, action = "", symbol = "Inbox") =>
  `<div class="empty">${symbol === "Inbox" ? landscape : icon(symbol, 33)}<h2>${esc(title)}</h2><p>${esc(text)}</p>${action}</div>`;
const status = (r) =>
  dot(
    { pass: "通过", fail: "未通过", review: "需复核" }[r.status] || "需复核",
    esc(r.status),
  );
const title = (p) =>
  /百分比/.test(p.rule) && /日期|对照期/.test(p.rule)
    ? "增减百分比的对比日期"
    : p.kind === "custom"
      ? "指定文字检查"
      : p.kind === "review" || p.kind === "condition"
        ? p.title === "工作偏好" || p.title === "自定义经验"
          ? p.rule.slice(0, 31) + (p.rule.length > 31 ? "…" : "")
          : p.title
        : kinds[p.kind][1];
function heading(p) {
  if (p.kind === "custom")
    return (p.forbidden ? "禁用" : "必含") + "「" + p.pattern + "」";
  if (p.kind === "condition") return p.rule.slice(0, 60);
  if (p.kind !== "review" || !["工作偏好", "自定义经验"].includes(p.title))
    return title(p);
  const rule = p.rule
    .replace(/^(?:以后|所有|每次|今后|往后)+[，, ]*/, "")
    .replace(/[。！.]$/, "");
  const requirement = rule.match(
    /^(.{2,14}?)(?:都要|必须|应该|需(?:要)?|应当)(.{2,22})$/,
  );
  return requirement
    ? requirement[1] + " · " + requirement[2]
    : rule.slice(0, 30) + (rule.length > 30 ? "…" : "");
}
const label = (p) => esc(p.target || "未指定 Skill");
const targets = (sel) =>
  '<option value="">选择目标 Skill</option>' +
  state.skills
    .map(
      (s) =>
        `<option value="${esc(s.name)}" ${s.name === sel ? "selected" : ""}>${esc(s.name)}</option>`,
    )
    .join("");
const method = (p) =>
  esc(state.policy[p.kind]) +
  (p.kind === "custom"
    ? " · " + (p.forbidden ? "禁用" : "必含") + "「" + esc(p.pattern) + "」"
    : "");
const syncText = (el, val) => {
  if (el && el.textContent !== String(val)) el.textContent = val;
};
const at = (el) => el?.focus({ preventScroll: true });
const showEl = (el) => {
  if (el)
    el.scrollIntoView({
      block: "nearest",
      behavior: reduce.matches ? "instant" : "smooth",
    });
};
function toast(msg, action = "", stay = false) {
  clearTimeout(timer);
  const bar = $("#notice");
  bar.innerHTML = esc(msg) + action;
  if (!stay)
    timer = setTimeout(() => bar.replaceChildren(), action ? 8500 : 4200);
}
function clearToast() {
  clearTimeout(timer);
  $("#notice").replaceChildren();
}
function alertBar(msg = "", act = "") {
  $("#alerts").innerHTML = msg ? esc(msg) + act : "";
}
async function api(cmd, args = {}, signal) {
  const res = await fetch("/api", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Trail": $("meta[name=trail-token]").content,
    },
    body: JSON.stringify({ cmd, workspace, ...args }),
    signal,
  });
  const data = await res.json();
  if (!res.ok || data.error) {
    const ex = Error(data.error || "操作失败，请重试");
    ex.known = !!data.error && res.status < 500;
    throw ex;
  }
  return data;
}
function liveText() {
  const l = state.live;
  if (!l)
    return state.demo
      ? "模拟事件 · 独立副本"
      : state.project
        ? "已接入项目"
        : "尚未接入";
  return (
    (l.scope === "all" ? "全窗口" : "当前会话") +
    " · " +
    (!l.active
      ? "已暂停"
      : l.status === "有建议待确认" && !records("pending").length
        ? "已连接"
        : l.status)
  );
}
function shell() {
  const navigation = Object.entries(pages)
    .map(([id, [symbol, text]]) =>
      btn(
        "page",
        id === "inbox" ? '收件箱<b id="count" aria-hidden="true"></b>' : text,
        symbol,
        "",
        key(id) + ` title="${text}" aria-label="${text}"`,
      ),
    )
    .join("");
  $("#header").innerHTML = `<div class="top">
    <a class="brand" href="#" data-act="home" aria-label="SkillTrail">
      <img alt="" src="/mark.svg" width="37" height="34">
      <svg width="105" height="23" aria-hidden="true" class="word"><use href="/icons.svg#TrailType"/></svg>
    </a>
    <nav aria-label="工作区">${navigation}</nav>
    <div class="connection">
      <div class="connection-line"><i aria-hidden="true"></i><span id="live"></span></div>
      <button type="button" class="access" data-act="settings" aria-label="设置"><span id="scope"></span>${icon("ChevronRight", 14)}</button>
    </div>
    <div class="tools">
    ${btn("switch", space() + icon("ChevronDown", 13), state.demo ? "FlaskConical" : "AppWindow", "space")}
    ${btn("settings", "", "Settings", "square", 'aria-label="接入设置" title="接入设置"')}</div>
  </div>`;
  main.innerHTML =
    '<div id="toolbar"></div><div id="drafts"></div><div id="body"></div>';
}
function connection() {
  const l = state.live;
  const unavailable = l && /失败|不可用/.test(l.status);
  const active = l ? l.active : Boolean(state.project);
  $(".connection").dataset.mode = unavailable ? "error" : active ? "on" : "off";
  syncText(
    $("#live"),
    state.demo
      ? "演示数据"
      : liveText().replace("全窗口 · 已连接", "所有窗口已连接"),
  );
  syncText(
    $("#scope"),
    state.demo
      ? "了解如何接入"
      : l?.scope === "all"
        ? l.reviewed
          ? `${l.names.length} 个 Skill · 已复核 ${l.reviewed} 条`
          : `已接入 ${l.names.length} 个 Skill`
        : l?.name || (state.project ? "查看接入项目" : "连接 Codex"),
  );
}
function chrome() {
  document
    .querySelectorAll("nav button")
    .forEach((b) =>
      b.setAttribute("aria-current", b.dataset.id === page ? "page" : "false"),
    );
  syncText($("#count"), records("pending").length || "");
  const tool = $("#toolbar");
  if (tool.dataset.for !== page) {
    tool.dataset.for = page;
    tool.innerHTML = `<h1>${pages[page][1]}</h1><span id="signal"></span><div class="tools">${btn("refresh", "", "RefreshCw", "square", 'aria-label="刷新" title="刷新"')}${page === "inbox" ? btn("add", "添加反馈", "Plus", "action-add") : page === "skills" ? btn("settings", "接入设置", "SlidersHorizontal", "outline") : ""}</div>`;
  }
  const slot = $("#signal");
  if (signal && !lookup(signal)) signal = 0;
  if (slot.dataset.id !== String(signal)) {
    slot.dataset.id = signal;
    slot.innerHTML = signal
      ? button("locate", "有新建议 · 查看", signal, "link")
      : "";
  }
  connection();
  mobileSignal();
  draftBar();
}
function mobileSignal() {
  const slot = $("#mobile-signal");
  if (slot && slot.dataset.id !== String(signal)) {
    slot.dataset.id = signal;
    slot.innerHTML = signal ? button("locate", "有新建议 · 查看", signal) : "";
  }
}
function savePlace() {
  if (!$("#list")) return;
  const memo = position();
  if ($("#list").clientHeight) memo.scroll = $("#list").scrollTop;
  if ($("#reader")?.clientHeight) memo.top = $("#reader").scrollTop;
}
function saveFocus() {
  const f = document.activeElement;
  if (!f?.dataset?.act) return;
  const { act, id } = f.dataset;
  return () =>
    at(
      [...main.querySelectorAll("[data-act]")].find(
        (b) => b.dataset.act === act && b.dataset.id === id,
      ) ||
        $("#reader") ||
        main,
    );
}
function grouping() {
  const tabs = groupKeys
    .map((g) =>
      button("filter", states[g] + '<span aria-hidden="true"></span>', g, ""),
    )
    .join("");
  return `<div class="split">
    <div class="segments" role="group" aria-label="审核状态">${tabs}</div>
    <aside><div id="list" aria-label="建议列表"></div></aside>
    <section id="detail" aria-label="建议详情"></section></div>`;
}
function shortDate(seconds) {
  const date = new Date(seconds * 1000);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString("zh-CN", {
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : date.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" });
}
function scopeOf(p) {
  if (!p?.target || !p.engine.includes("语义匹配")) return "";
  const description = state.skills.find(
    (s) => s.name === p.target,
  )?.description;
  return description?.split(/[。！？\n]/)[0].slice(0, 75) || "";
}
function syncRows(rows, reset) {
  const list = $("#list"),
    memo = position(),
    old = [...list.children],
    anchor = old.find((n) => n.offsetTop + n.offsetHeight > list.scrollTop),
    shift = anchor?.offsetTop - list.scrollTop;
  const map = new Map(old.map((el) => [el.dataset.id, el]));
  const fragKeys = new Set(rows.map((p) => String(p.id)));
  for (const el of old) if (!fragKeys.has(el.dataset.id)) el.remove();
  let cursor = list.firstElementChild;
  rows.forEach((p) => {
    let b = map.get(String(p.id));
    if (!b) {
      b = document.createElement("button");
      b.type = "button";
      b.className = "row";
      b.dataset.act = "pick";
      b.dataset.id = p.id;
    }
    if (b !== cursor) list.insertBefore(b, cursor);
    cursor = b.nextElementSibling;
    const mark = JSON.stringify([
      p.target,
      p.rule,
      p.kind,
      p.seen,
      p.title,
      p.created,
      p.status,
      p.pattern,
      p.forbidden,
      scopeOf(p),
    ]);
    if (mark !== b._mark) {
      b._mark = mark;
      const caption = p.kind === "custom" ? heading(p) : title(p);
      b.innerHTML = `<span class="rowtop"><small>${label(p)}</small><time>${shortDate(p.created)}</time></span>
        <b>${esc(caption)}</b><span class="excerpt">${p.seen > 1 ? p.seen + " 次 · " : ""}${esc(scopeOf(p) || (p.quote === caption ? p.rule : p.quote))}</span>`;
    }
    b.setAttribute("aria-current", String(memo.id === p.id));
  });
  if (reset) list.scrollTop = memo.scroll;
  else if (anchor?.isConnected && list.clientHeight)
    list.scrollTop = anchor.offsetTop - shift;
}
const landscape =
  '<svg class="landscape" aria-hidden="true" viewBox="0 0 520 216"><use href="/icons.svg#Trail"/></svg>';
function blank() {
  if (missing)
    return empty(
      "这条建议已失效",
      "请核对链接或返回收件箱查看其他建议。",
      btn("home", "返回收件箱", "", "outline"),
    );
  if (group === "active")
    return empty(
      "还没有采纳的规则",
      "在待审核中选择建议，预览差异并确认写入后，就能在这里检查作品。",
      button("filter", "查看待审核", "pending"),
      "CheckCheck",
    );
  if (group === "ignored")
    return empty(
      "没有已忽略的建议",
      "忽略的建议留在这里，随时可以恢复到待审核。",
      "",
      "History",
    );
  const l = state.live;
  if (l?.scope === "all" && l.active) {
    const ready =
      l.status === "正在连接"
        ? "正在连接 Codex"
        : l.status === "会话暂不可用"
          ? "暂时读不到会话"
          : l.status.includes("失败")
            ? "本机模型暂不可用"
            : l.status === "正在本机判断"
              ? "正在判断这条反馈"
              : "";
    const info = ready
      ? "你可以在接入设置中查看当前状态。"
      : "在任一 Codex 窗口提出纠正后，<br>你可以在这里核对建议，再决定是否写入。";
    const access = ready
      ? "查看接入范围"
      : `<span class="full-scope">查看接入范围</span><span class="small-scope">已接入 ${l.names.length} 个 Skill</span>`;
    return `<div class="empty waiting">${landscape}<h2>${ready || "暂无待审核的建议"}</h2>
      <p>${info}</p>
      ${btn("settings", access + icon("ArrowRight", 15), "", "link")}</div>`;
  }
  return empty(
    "这里暂时没有建议",
    state.demo
      ? "添加一条模拟反馈，体验从建议到写入的过程。"
      : l
        ? !l.active
          ? "监听已暂停，恢复后只处理新消息。"
          : "当前窗口出现可复用的小程序复盘纠正后，新建议会显示在这里。"
        : state.project
          ? "项目里新增的可复用纠正会显示在这里。"
          : "可以手动添加反馈，或先选择 Codex 接入范围。",
    btn(
      state.demo ? "add" : "settings",
      state.demo ? "添加反馈" : "查看接入设置",
      "",
      "outline",
    ),
  );
}
// A proposed, unedited match can be reviewed and confirmed in the same pane.
// The version token lives on that pane only. Never transfer it across selections.
function inlineMatch(p) {
  return (
    p?.status === "pending" &&
    !state.demo &&
    p.target &&
    state.live?.scope === "all" &&
    state.live.names.includes(p.target) &&
    (p.engine.includes("语义匹配") || p.engine.endsWith("· 全窗口")) &&
    !drafts.has(p.id)
  );
}
async function loadInline(p, pane) {
  const content = pane.querySelector(".inline-change");
  if (!content) return;
  const button = pane.querySelector('[data-act="approve"]');
  const args = ruleValues(p);
  try {
    const r = await api("change", args);
    if (!content.isConnected || r.name !== p.target) return;
    if (r.blocked) {
      content.parentElement.open = true;
      content.innerHTML = related(r.assessment);
      button.outerHTML = btn(
        "preview",
        r.assessment.duplicate ? "查看重复" : "核对冲突",
        "GitCompare",
        "primary",
      );
      return;
    }
    if (!r.token) return;
    content.innerHTML = diff(r.diff);
    button._review = { args, token: r.token };
    button.disabled = false;
  } catch (e) {
    if (!content.isConnected) return;
    content.parentElement.open = true;
    content.textContent = e.known ? e.message : "无法读取变更，请重新预览。";
    button.outerHTML = btn("preview", "重新预览", "RefreshCw", "primary");
  }
}
function documentView(p, flash) {
  if (!p) return blank();
  const pending = p.status === "pending",
    active = p.status === "active";
  const origin = state.demo
    ? p.engine === "手动添加"
      ? "手动添加"
      : "示例反馈"
    : p.engine.includes("Qwen")
      ? "Codex"
      : "本机反馈";
  const inline = inlineMatch(p);
  const byline = p.engine.includes("语义匹配")
    ? "Codex · 本机语义匹配"
    : origin === p.engine
      ? origin
      : origin + " · " + p.engine;
  const hint = pending
    ? inline
      ? "仅修改上方文件，可在版本历史撤回"
      : p.target
        ? "下一步核对差异，确认后才写入"
        : "选择目标后可预览差异"
    : active
      ? "已写入" + (state.demo ? "演示副本" : "本机文件")
      : "未写入，可随时恢复";
  return `<div class="back">${btn("back", "建议列表", "ChevronLeft", "link")}<span id="mobile-signal"></span></div>
<div id="reader" tabindex="-1"><div class="paper">
<div class="byline"><span><strong class="mobile-status">${states[p.status]}</strong>${esc(byline)}</span>${pending ? btn("model", "本地模型复核", "Radar", "link") : ""}</div>
<h2 class="subject">${esc(heading(p))}</h2>
<div class="target">${icon("FileText", 16)}<code>${p.target ? pathOf(p.target) : "未指定 Skill"}</code><span class="basis">${esc(p.basis)}</span></div>
${scopeOf(p) ? '<p class="profile">' + esc(scopeOf(p)) + "</p>" : ""}
<section class="change"><div class="line"><h3>${inline ? "写入预览" : pending ? "拟写入的规则" : active ? "已写入的规则" : "已忽略的规则 · 未写入"}</h3>${pending ? btn("edit", "编辑", "Pencil", "link") : ""}</div>
<div class="rule ${flash ? "flash" : ""} ${pending ? "plus" : ""}"><span aria-hidden="true">${pending ? "+" : active ? "✓" : "·"}</span><div>${esc(p.rule)}</div></div>
${inline ? '<details class="inline-review"><summary>查看完整文件差异</summary><div class="inline-change" role="status">正在核对文件…</div></details>' : ""}</section>
<div class="fact original"><h3>原始反馈</h3><div class="quote">${esc(p.quote)}<small>${times(p.created)}　·　出现 ${p.seen} 次</small></div></div>
<div class="fact method"><h3>检查方式</h3><div>${method(p)}</div>${["review", "custom", "condition"].includes(p.kind) ? "" : btn("samples", "运行示例", "Play", "link")}${inline ? btn("preview", "查看差异与对照", "GitCompare", "link") : ""}</div>
<small class="phonehint">${hint}</small></div></div>
<div class="actions"><small>${icon("Lock", 14)}${hint}</small><div class="tools">${pending ? btn("ignore", "忽略", "", "quiet") + (inline ? btn("approve", "确认写入", "Check", "primary", "disabled") : btn(p.target ? "preview" : "edit", p.target ? "预览并采纳" : "选择目标 Skill", p.target ? "Check" : "Layers", "primary")) : active ? btn("history", "查看历史", "History", "quiet") + btn("testthis", "检查作品", "ShieldCheck", "primary") : btn("restore", "恢复到待审核", "Undo2", "outline")}</div></div>`;
}
function inbox({ reset = false, flash = false, adjacent = 0 } = {}) {
  if (!$("#list")) {
    $("#body").innerHTML = grouping();
    reset = true;
  }
  const memo = position(),
    rows = records(group);
  if (!rows.some((p) => p.id === memo.id) && !missing) {
    memo.id = rows[Math.min(adjacent, rows.length - 1)]?.id;
    memo.top = 0;
  }
  const p = missing ? null : current();
  trackReview(
    p?.status === "pending" && (!mobile.matches || detail) ? p.id : null,
  );
  const seg = $(".segments");
  $(".split").classList.toggle("no-items", !rows.length || missing);
  seg.querySelectorAll("button").forEach((b) => {
    const n = records(b.dataset.id).length;
    syncText(b.querySelector("span"), n || "");
  });
  seg
    .querySelectorAll("button")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.id === group)),
    );
  $(".split").classList.toggle("reading", detail);
  syncRows(rows, reset);
  const el = $("#detail"),
    mark = JSON.stringify([
      p || [
        group,
        missing,
        liveText(),
        state.live?.reviewed,
        state.live?.names?.length,
      ],
      p && state.live?.locations?.[p.target],
      !!inlineMatch(p),
      scopeOf(p),
    ]);
  if (mark !== el._mark) {
    const same = el.dataset.id === String(p?.id),
      f = el.contains(document.activeElement) ? saveFocus() : null,
      top = same ? $("#reader")?.scrollTop : memo.top;
    el._mark = mark;
    el.dataset.id = p?.id;
    el.innerHTML = documentView(p, flash);
    if (inlineMatch(p)) loadInline(p, el);
    if ($("#reader")) $("#reader").scrollTop = top || 0;
    f?.();
  }
  mobileSignal();
}
function jump(id, open = true) {
  savePlace();
  page = "inbox";
  const p = lookup(id);
  missing = !p;
  detail = true;
  if (p) {
    group = p.status;
    const m = position();
    if (m.id !== p.id) m.top = 0;
    m.id = p.id;
    if (p.id === signal) signal = 0;
  }
  if (open && mobile.matches && !history.state?.detail)
    history.pushState({ detail: true, workspace }, "", location.pathname);
  render(true);
  showEl($(".row[aria-current=true]"));
  at($("#reader") || $("#detail button"));
}
function leaveDetail() {
  detail = false;
  missing = false;
  if (history.state?.detail)
    history.replaceState({ workspace }, "", location.pathname);
}
function returnList() {
  savePlace();
  leaveDetail();
  page = "inbox";
  render(true);
  at($(".row[aria-current=true]") || $(".segments button"));
}
window.addEventListener("popstate", (e) => {
  if (e.state?.workspace !== workspace) {
    history.replaceState({ workspace }, "", location.pathname);
    return;
  }
  if (dlg.open) {
    closeModal();
    return;
  }
  if (page === "inbox" && detail) returnList();
});
mobile.addEventListener("change", () => {
  if (page === "inbox" && state) inbox({ reset: true });
});
function library() {
  return `<div class="sheet"><div class="sheethead"><span>共 ${state.skills.length} 个 Skill</span><div class="finder">${icon("Search", 16)}<input id="search" type="search" placeholder="查找名称或用途" aria-label="查找技能"></div></div>
<div id="catalog">${
    state.skills
      .map((s) => {
        const n = records("active").filter((p) => p.target === s.name).length;
        const on =
          state.live?.scope === "all"
            ? state.live.names.includes(s.name)
            : state.live?.name === s.name ||
              (state.project && state.enabled.includes(s.name));
        return `<section class="entry">
          <div class="skill-name"><h3>${esc(s.name)}</h3><small><i class="dot ${on && state.live?.active !== false ? "online" : ""}"></i>${state.demo ? "演示副本" : on ? (state.live && !state.live.active ? "已暂停" : "已接入") : "未监听"}<span>${n} 条规则</span></small></div>
          <p class="grow">${esc(s.description)}</p>
          <div class="tools">${button("rules", "查看规则", s.name, "quiet")}${button("upgrade", state.demo ? "模拟上游更新" : "检查上游更新", s.name, "link", "GitBranch")}</div></section>`;
      })
      .join("") ||
    empty(
      "还没有接入 Skill",
      "从接入设置中选择范围。",
      btn("settings", "接入 Codex", "", "outline"),
      "Layers",
    )
  }</div><p id="noMatch" hidden>没有匹配的技能，试试其他关键词。</p></div>`;
}
function versionLog() {
  const later = new Set(),
    focus = logTarget && state.history.find((x) => x.proposal === logTarget);
  return `<div class="sheet"><div class="sheethead"><span>共 ${state.history.length} 次变更</span><small>最新在前，记录仅保存在本机</small></div>${
    state.history
      .map((h) => {
        const warn = later.has(h.name) && !h.reverted;
        if (!h.reverted) later.add(h.name);
        return `<section class="entry logline ${h === focus ? "located" : ""}" tabindex="-1"><time>${times(h.created)}</time><span aria-hidden="true" class="event">${icon(h.proposal ? "FileCheck" : "GitBranch", 16)}</span><div class="grow"><small>${esc(h.name)}</small><h3>${esc(h.title)} ${h.reverted ? dot("已撤回") : ""}</h3>${warn ? "<p>此后还有改动，请先核对后续版本。撤回前会检查文件内容。</p>" : ""}</div>
<div class="tools">${button("diff", "查看差异", h.id, "link", "GitCompare")}${h.reverted ? (lookup(h.proposal)?.status === "pending" ? button("locate", "查看待审核", h.proposal, "outline") : "") : button("undo", "撤回", h.id, "outline", "Undo2")}</div></section>`;
      })
      .join("") ||
    empty(
      "尚无变更",
      "采纳规则或合并上游更新后，可在这里查看差异和撤回。",
      "",
      "History",
    )
  }</div>`;
}
const formats = {
  title: "Markdown 标题或 PPTX 标题占位符。仅筛查结论线索，含义需人工确认。",
  condition:
    "按规则检查日期、时间戳、行长、来源或百分数等可观察条件，请一份一份检查。",
  decimal: "首行摘要，1–5 行两列 CSV，例如「参赛人数,200」。",
  viewport: "静态 HTML。只检查 viewport 和部分固定宽度，不执行脚本。",
  sections: "UTF-8 文档，检查背景、方案和指标。",
  custom: "UTF-8 文本，按指定原文匹配。",
  review: "请对照规则人工复核作品，此项不自动判定。",
};
function checkLog() {
  $("#checks").innerHTML =
    state.checks
      .map(
        (c) =>
          `<div class="record">${status(c)}<div><b>${esc(c.name)} · #${c.proposal} ${esc(title(lookup(c.proposal) || { kind: "review", title: "历史规则" }))}</b><p>${esc(c.detail)}</p><small>${times(c.created)}</small></div></div>`,
      )
      .join("") || "<p>检查作品后，结果将保留在这里。</p>";
}
function work() {
  return works.get(curTest);
}
function tests() {
  const active = records("active");
  if (!active.some((p) => p.id === curTest)) curTest = active[0]?.id;
  const item = lookup(curTest);
  if (!$("#checks"))
    $("#body").innerHTML =
      `<div class="columns"><section class="sheet"><h2>检查作品</h2><div id="testPanel"></div></section><section class="sheet"><h2>检查记录 <small>最近 100 项</small></h2><div id="checks"></div></section></div>`;
  checkLog();
  const panel = $("#testPanel");
  if (!item) {
    panel.innerHTML = empty(
      "先采纳一条规则",
      "确认写入后就能检查作品。",
      btn("home", "打开收件箱", "Inbox", "outline"),
      "ShieldCheck",
    );
    return;
  }
  if (!$("#testSelect"))
    panel.innerHTML =
      '<label>选择规则<select id="testSelect"></select></label><div id="work"></div>';
  const opts = active
    .map(
      (p) =>
        `<option value="${p.id}">#${p.id} · ${label(p)} · ${esc(p.rule.slice(0, 40))}</option>`,
    )
    .join("");
  if ($("#testSelect")._html !== opts) {
    $("#testSelect").innerHTML = opts;
    $("#testSelect")._html = opts;
  }
  $("#testSelect").value = curTest;
  const signature = JSON.stringify(ruleValues(item));
  if (work()?.signature !== signature) {
    const node = document.createElement("div");
    node.innerHTML = `<p class="statement">${esc(item.rule)}</p><small>${method(item)}</small>${
      item.kind === "review"
        ? ""
        : `<div class="sources">${btn("text", "粘贴内容") + btn("file", "选择文件")}</div><div id="paste"><textarea id="artifact" aria-label="作品片段" placeholder="粘贴作品内容"></textarea>${!["custom", "condition"].includes(item.kind) ? btn("fill", "填入示例", "FileText", "link") : ""}</div>
<div id="upload" hidden><input type="file" id="file" aria-label="选择本地文件">${btn("remove", "移除文件", "", "link")}</div><small id="source"></small>`
    }<p>${formats[item.kind]}</p>${button("outcome", "记录实际任务", item.id, "link", "Plus")}${item.kind === "review" ? "" : `<div id="last" role="status"></div>${btn("verify", "开始检查", "Play", "primary")}`}`;
    works.set(curTest, { node, signature, source: "text" });
  }
  if ($("#work").firstChild !== work().node)
    $("#work").replaceChildren(work().node);
  sourceInfo();
}
function sourceInfo(dirty = false) {
  if (!$("#file")) return;
  const w = work(),
    file = w.source === "file",
    f = $("#file").files[0];
  w.dirty ||= dirty;
  $("#paste").hidden = file;
  $("#upload").hidden = !file;
  $('[data-act="remove"]').hidden = !f;
  document
    .querySelectorAll(".sources button")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.act === w.source)),
    );
  $("#source").textContent =
    "本次检查" +
    (file ? (f ? "文件 · " + f.name : "所选文件") : "粘贴内容") +
    "　·　最大 4 MB";
  $("#last").innerHTML = w.result
    ? `<small>上次检查 · ${esc(w.label)}</small>${status(w.result)} ${esc(w.result.detail)}${w.dirty ? "<p>内容已修改，待重新检查</p>" : ""}`
    : "";
}
async function verify() {
  const w = work(),
    file = w.source === "file",
    blob = file ? $("#file").files[0] : new Blob([$("#artifact").value]);
  if (!blob?.size || blob.size > 4194304)
    return invalid(
      file ? "file" : "artifact",
      "请提供非空且不超过 4 MB 的作品",
    );
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let raw = "";
  for (let i = 0; i < bytes.length; i += 16000)
    raw += String.fromCharCode(...bytes.subarray(i, i + 16000));
  await commit(
    "verify",
    { id: curTest, data: btoa(raw) },
    (r) => {
      w.result = r;
      w.dirty = false;
      w.label = file ? blob.name : "粘贴内容";
      sourceInfo();
    },
    (r) =>
      modal("本次检查", status(r) + "<p>" + esc(r.detail) + "</p>", done()),
  );
}
function render(reset = false, adjacent = 0) {
  if (!$("#toolbar")) shell();
  chrome();
  const body = $("#body"),
    change = body.dataset.page !== page;
  if (change) {
    body.dataset.page = page;
    body.replaceChildren();
    body.scrollTop = 0;
  }
  if (page === "inbox") {
    inbox({ reset, adjacent });
    return;
  }
  trackReview(null);
  if (page === "metrics") {
    body.innerHTML = measurePage();
    return;
  }
  if (page === "tests") return tests();
  const f = body.contains(document.activeElement) ? saveFocus() : null,
    term = $("#search")?.value;
  body.innerHTML = page === "log" ? versionLog() : library();
  if (term) {
    $("#search").value = term;
    search();
  }
  f?.();
  if (page === "log" && logTarget && change) {
    showEl($(".located"));
    at($(".located"));
  }
}
function search() {
  const term = $("#search").value.toLowerCase().trim();
  const entries = [...document.querySelectorAll("#catalog .entry")];
  entries.forEach(
    (el) => (el.hidden = !el.textContent.toLowerCase().includes(term)),
  );
  $("#noMatch").hidden = !entries.length || entries.some((el) => !el.hidden);
}
function update(next, reset = false) {
  const idx = state
    ? Math.max(
        0,
        records(group).findIndex((p) => p.id === position().id),
      )
    : 0;
  if (state && next.live?.latest && next.live.latest !== state.live?.latest)
    signal = next.live.latest;
  if (state) savePlace();
  state = next;
  if (link !== null) {
    const id = link;
    link = null;
    jump(id);
    return;
  }
  render(reset, idx);
}
function navigate(dest) {
  savePlace();
  leaveDetail();
  page = dest;
  clearToast();
  if (!recovering) alertBar();
  render(true);
}
async function refresh() {
  const v = ++revision;
  let next;
  try {
    next = await api("state");
  } catch (e) {
    if (v === revision) throw e;
    return;
  }
  if (v !== revision) return;
  if (recovering) {
    const task = recovering;
    recovering = null;
    alertBar();
    task(next);
    return;
  }
  alertBar();
  update(next);
}
function failRead(ex) {
  alertBar(
    "刷新失败，" + (ex.known ? ex.message : "请检查本机服务。"),
    btn("refresh", "重试读取", "", "link"),
  );
}
async function commit(cmd, args, saved = () => {}, after = () => {}) {
  if (writing || recovering) return;
  writing = true;
  revision++;
  main.inert = true;
  $("#header").inert = true;
  if (dlg.open) dlg.classList.add("saving");
  const controls = [
    ...document.querySelectorAll(
      "dialog input,dialog select,dialog textarea,#testPanel input,#testPanel select,#testPanel textarea",
    ),
  ].filter((n) => !n.disabled);
  controls.forEach((n) => (n.disabled = true));
  let result;
  try {
    try {
      result = await api(cmd, args);
    } catch (e) {
      if (e.known) throw e;
      if (form) {
        form.data = values();
        if (JSON.stringify(form.data) !== form.original)
          drafts.set(form.id, form);
      }
      finishModal();
      recovering = (next) => {
        update(next);
        toast("已重新读取，请核实最新状态后再操作。");
      };
      alertBar(
        "提交结果尚不明确，请先核实状态。",
        btn("refresh", "核实状态", "", "link"),
      );
      return;
    }
    saved(result);
    const apply = (next) => {
      update(next);
      after(result);
    };
    let next;
    try {
      next = await api("state");
    } catch {
      finishModal();
      recovering = apply;
      alertBar("已保存，列表刷新失败", btn("refresh", "重试读取", "", "link"));
      return;
    }
    main.inert = false;
    $("#header").inert = false;
    finishModal();
    apply(next);
  } finally {
    writing = false;
    main.inert = false;
    $("#header").inert = false;
    dlg.classList.remove("saving");
    controls.forEach((n) => (n.disabled = false));
  }
}
const done = () => btn("close", "完成", "", "primary"),
  cancel = () => btn("close", "取消", "", "quiet");
function modal(name, html, foot = "", focus = "", wide = false) {
  if (!dlg.open) returnFocus = document.activeElement;
  dlg.classList.toggle("wide", wide);
  dlg.innerHTML = `<header><h2 id="dialog-title" tabindex="-1">${esc(name)}</h2>${btn("close", "", "X", "square", 'aria-label="关闭弹窗"')}</header><div class="content">${html}</div><div id="error" role="alert"></div><footer>${foot || done()}</footer>`;
  if (!dlg.open) dlg.showModal();
  at($(focus || "#dialog-title"));
  if (focus) $(focus)?.scrollIntoView({ block: "nearest" });
}
function finishModal() {
  pendingRead?.abort();
  pendingRead = null;
  form = null;
  previewData = null;
  if (dlg.open) {
    dlg.close();
    dlg.replaceChildren();
    at(returnFocus?.isConnected ? returnFocus : $("#reader") || main);
  }
}
function invalid(id, msg) {
  const el = $("#" + id);
  el.setAttribute("aria-invalid", "true");
  let small = el.nextElementSibling;
  if (!small?.classList.contains("problem")) {
    small = document.createElement("small");
    small.className = "problem";
    small.setAttribute("role", "alert");
    el.after(small);
  }
  small.textContent = msg;
  el.focus();
  showEl(el);
}
function values() {
  if (!form) return null;
  if ($("#feedback"))
    return { text: $("#feedback").value, target: $("#target").value };
  if ($("#rule"))
    return {
      op: "accept",
      id: form.id,
      target: $("#target").value,
      rule: $("#rule").value,
      kind: $("#kind").value,
      pattern: $("#pattern").value,
      forbidden: $("#forbidden").value === "1",
    };
  return form.data;
}
function closeModal() {
  if (writing) return;
  if (form) {
    form.data = values();
    if (JSON.stringify(form.data) !== form.original) drafts.set(form.id, form);
    else drafts.delete(form.id);
  }
  finishModal();
  draftBar();
}
function draftBar() {
  if (!$("#drafts")) return;
  if (
    page === "inbox" &&
    $("#list") &&
    !!$("#detail .inline-change") !== !!(!missing && inlineMatch(current()))
  )
    inbox();
  const id = position().id,
    d = drafts.get(id) || drafts.get("add");
  const text =
    page === "inbox" && d && (d.id === "add" || current()?.status === "pending")
      ? `<span>${d.id === "add" ? "反馈" : "规则"}尚未提交</span>${button("resume", "继续编辑", d.id)}${button("discard", "放弃修改", d.id, "quiet")}`
      : "";
  if ($("#drafts")._text !== text) {
    $("#drafts")._text = text;
    $("#drafts").innerHTML = text;
  }
}
const ruleValues = (p) => ({
  op: "accept",
  id: p.id,
  target: p.target,
  rule: p.rule,
  kind: p.kind,
  pattern: p.pattern,
  forbidden: !!p.forbidden,
});
function editor(id, custom = null, focus = "") {
  const add = id === "add",
    initial = add ? { text: "", target: "" } : ruleValues(lookup(id));
  form = custom ||
    drafts.get(id) || { id, original: JSON.stringify(initial), data: initial };
  const d = form.data;
  previewData = null;
  if (add)
    return modal(
      "添加反馈",
      `<label>需要改进的地方<textarea id="feedback" maxlength="480" placeholder="描述希望在之后任务中复用的要求">${esc(d.text)}</textarea></label><small id="length">${d.text.length} / 480 字</small>
<label>关联 Skill <small>可选</small><select id="target">${targets(d.target).replace("选择目标 Skill", "暂不指定")}</select></label><p>可在审核时调整目标和规则。此步骤不会修改文件。</p>`,
      cancel() + btn("create", "加入待审核", "Plus", "primary"),
      "#feedback",
    );
  modal(
    "编辑规则",
    `<label>目标 Skill<select id="target">${targets(d.target)}</select></label><label>规则 <small>单行 1–600 字，可自动换行</small><textarea id="rule" maxlength="600">${esc(d.rule)}</textarea></label>
<label>检查方式<select id="kind">${Object.entries(state.policy)
      .map(
        ([k, v]) =>
          `<option value="${esc(k)}" ${d.kind === k ? "selected" : ""}>${esc(v)}</option>`,
      )
      .join("")}</select></label>
<div id="custom" ${d.kind === "custom" ? "" : "hidden"}><label>匹配方向<select id="forbidden"><option value="0">必须包含</option><option value="1" ${d.forbidden ? "selected" : ""}>禁止出现</option></select></label><label>匹配原文<input id="pattern" value="${esc(d.pattern)}"></label></div>`,
    cancel() + btn("edited", "预览修改", "GitCompare", "primary"),
    focus || (!d.target ? "#target" : "#rule"),
  );
}
function diff(text) {
  return (
    '<pre class="diff">' +
    text
      .split("\n")
      .map((line) =>
        line.startsWith("@@")
          ? `<span class="range">${esc(line)}</span>`
          : `<span class="${line.startsWith("+") ? "plus" : line.startsWith("-") ? "minus" : line.startsWith("@@") ? "range" : ""}"><i>${esc(line.slice(0, 1))}</i><span>${esc(line.slice(1))}</span></span>`,
      )
      .join("\n") +
    "</pre>"
  );
}
async function read(cmd, args, progress, fn) {
  const controller = new AbortController();
  pendingRead = controller;
  const el = document.createElement("div");
  el.className = "progress";
  el.setAttribute("role", "status");
  el.textContent = progress;
  dlg.querySelector("footer").prepend(el);
  const lock = [
    ...dlg.querySelectorAll(
      "input,select,textarea,footer button:not([data-act=close])",
    ),
  ];
  lock.forEach((n) => (n.disabled = true));
  try {
    const result = await api(cmd, args, controller.signal);
    if (controller === pendingRead && dlg.open) fn(result);
  } catch (e) {
    if (controller === pendingRead) throw e;
  } finally {
    if (controller === pendingRead) pendingRead = null;
    el.remove();
    lock.forEach((n) => (n.disabled = false));
  }
}
const confirms = { accept: "确认写入", upgrade: "确认合并", undo: "确认撤回" };
async function preview(d, trial = null, previousToken = "") {
  if (d.op === "accept") {
    if (!form) form = { id: d.id, original: JSON.stringify(d), data: d };
    form.data = d;
    if (!d.target) return invalid("target", "请选择目标 Skill");
    if (!d.rule.trim() || d.rule.length > 600 || /[\n\r\0]|<!--/.test(d.rule))
      return $("#rule")
        ? invalid("rule", "请使用单行 1–600 字的普通文字")
        : editor(d.id, form);
    if (d.kind === "custom" && !d.pattern.trim())
      return invalid("pattern", "请输入要匹配的文字");
  }
  previewData = { args: d };
  if (!dlg.open) modal("核对变更", "<p>正在读取当前文件…</p>", cancel());
  await read(
    "change",
    d,
    d.op === "upgrade" ? "正在读取上游文件并对比…" : "正在生成差异…",
    (r) => {
      if (r.blocked) return resolvePlan(d, r);
      if (previousToken !== r.token) trial = null;
      previewData = { args: d, token: r.token };
      modal(
        r.title,
        `<div class="target">${icon("FileText")}<code>${pathOf(r.name)}</code></div><p>${space()} · ${state.demo ? "仅修改独立的演示副本。" : "仅修改本机 SKILL.md。写入前的内容保存在本机版本库。"}${d.op === "undo" ? "将文件恢复至此次变更之前。" : ""}</p>
${d.op === "upgrade" ? `<div class="risk">来源 · ${esc(d.source || "内置模拟上游")}<br>上游可能包含不可信指令。只更新 SKILL.md，不更新脚本或资源。</div>` : ""}
${d.resolution === "replace" ? '<p class="risk">请核对替换范围与保留的条件。对应的旧版检查将停用。撤回后可恢复。</p>' : ""}
${trial ? `<p class="risk">同题对照 · ${outcomes[trial]}。请结合两版输出再决定。</p>` : ""}
${diff(r.diff)}${d.op === "accept" && !d.resolution && state.retrieval ? `<div id="neighbors">${btn("neighbors", "查找措辞不同的相近指令", "Search", "link")}</div>` : ""}${d.op === "accept" ? "<p>检查方式 · " + method(d) + "</p>" : ""}`,
        (d.op === "accept"
          ? btn("backedit", "继续编辑", "Pencil", "link") +
            btn("startPair", "对照两版", "GitCompare", "outline")
          : cancel()) + btn("apply", confirms[d.op], "Check", "primary"),
        "",
        true,
      );
    },
  );
}
async function applyPreview() {
  if (!previewData?.token) return;
  const { args: d, token } = previewData,
    h = state.history.find((h) => h.id === d.id);
  previewData = null;
  try {
    await commit(
      "change",
      { ...d, token, apply: true, review_ms: elapsed(d.id) },
      () => {
        if (d.op === "accept") drafts.delete(d.id);
      },
      () => {
        if (d.op === "accept") {
          jump(d.id);
          toast("已写入，可在版本历史撤回");
        }
        if (d.op === "upgrade")
          toast("已合并上游文件", btn("historyAll", "查看历史", "", "link"));
        if (d.op === "undo") {
          logTarget = null;
          toast(
            h?.proposal ? "规则已恢复到待审核" : "已撤回上游更新",
            h?.proposal ? button("locate", "查看待审核", h.proposal) : "",
          );
        }
      },
    );
  } catch (e) {
    if (!$("[data-act=apply]")) throw e;
    previewData = { args: d };
    $("[data-act=apply]").outerHTML = btn(
      "repreview",
      "重新预览",
      "RefreshCw",
      "primary",
    );
    throw e;
  }
}
function sampleCard(row) {
  const a = row.bad,
    b = row.good;
  let i = 0,
    j = 0;
  while (i < a.length && a[i] === b[i]) i++;
  while (j < Math.min(a.length, b.length) - i && a.at(-j - 1) === b.at(-j - 1))
    j++;
  const changed = (s) =>
    esc(s.slice(0, i)) +
    "<mark>" +
    esc(s.slice(i, s.length - j)) +
    "</mark>" +
    esc(s.slice(s.length - j));
  return `<section class="sample"><h3>${esc(row.name)}</h3><div class="pair">${[
    ["原始样例", row.before, a],
    ["修订样例", row.after, b],
  ]
    .map(
      ([name, r, s]) =>
        `<div><b>${name}</b>${status(r)}<p>${esc(r.detail)}</p>${a !== b ? `<pre>${changed(s)}</pre>` : ""}</div>`,
    )
    .join(
      "",
    )}</div>${a === b ? `<details open><summary>内容相同 · 原始与修订原文</summary><pre>${esc(a)}</pre></details>` : ""}</section>`;
}
function settings() {
  if (state.demo)
    return modal(
      "接入 Codex",
      "<p>演示空间使用独立副本。切换到本机空间后可选择接入范围，切换本身不会授权。</p>",
      btn("local", "切换到本机空间", "ArrowRight", "primary"),
    );
  const l = state.live,
    all = l?.scope === "all";
  const multiInfo =
    (all && l.semantic === false
      ? "<p>语义检索暂不可用。明确点名和调用记录仍有效，其他建议可能需要手动选目标。</p>"
      : "<p>无需点名或调用 Skill。MiniLM 按当前任务和对话检索。明确要求优先走快速匹配，遇到歧义时可用本机 Qwen 复核。证据不足会请你选择。</p>") +
    "<p>只处理开启后的新消息。每个窗口最多暂存 3 轮任务与最终答复的短摘录，仅在本机内存保留 30 分钟，暂停即清除。跳过工具输出和系统目录，仅匹配可写的用户 Skill。</p><p>候选纠正、技能副本和变更历史仅存本机。脱敏可能遗漏敏感信息，处理私密项目时请先暂停。</p>";
  if (l)
    return modal(
      all ? "全窗口接入" : "当前会话接入",
      `<h3>${esc(liveText())}</h3><p>${esc(l.engine)} · 本次已复核 ${l.reviewed} 条</p>
${installHelp()}${all ? `<b>当前匹配范围 · ${l.names.length} 个用户 Skill</b>${multiInfo}<div class="setup-help"><b>最终回复初筛 · ${l.finals ? "已开启" : "已关闭"}</b><p>只核对开启后的新任务。根据明确的调用或任务主题，在内存中检查最终回复的文本，不打开链接。只存检查摘要，无法代替真实效果记录。切换会清空临时上下文。</p>${btn("autoFinal", l.finals ? "关闭回复初筛" : "开启回复初筛", "ShieldCheck", "outline")}</div>` : `<p>仅跟随原先指定的 Codex 窗口，处理与 ${esc(l.name)} 有关的复盘纠正。</p>`}
<p>暂停期间不会补读。修改用户级 Skill 会影响后续任务，每次写入都需确认。已有 Hooks 保持不变。</p>${all ? (l.single ? btn("single", "切回原单窗口", "", "link") : btn("off", "断开全窗口接入", "", "link")) : state.offline ? btn("scope", "扩展到所有窗口", "Layers", "link") : ""}`,
      cancel() +
        btn(
          "toggleLive",
          l.active ? "暂停监听" : "恢复监听",
          l.active ? "Lock" : "Play",
          "primary",
        ),
    );
  modal(
    "接入 Codex",
    `<p>可以授权指定项目的事件。断开后将停止接收新事件，已有记录保留。</p>${!state.project && state.offline ? btn("scope", "接入所有窗口", "Layers", "outline") : ""}${installHelp()}<div id="connectPanel"></div>`,
    cancel(),
  );
  return read("discover", {}, "正在查找用户 Skill…", (data) => {
    $("#connectPanel").innerHTML =
      `<label>项目绝对路径<input id="project" value="${esc(state.project)}" placeholder="~/Documents/my-project"></label><h3>允许接入的 Skill</h3><div class="choices">${data.available.map((name) => `<label><input type="checkbox" value="${esc(name)}" ${state.enabled.includes(name) ? "checked" : ""}>${esc(name)}</label>`).join("") || "未找到用户级 Skill"}</div><p>将向 hooks.json 加入三个本地命令，保留现有事件。请在 Codex 核对并信任新增 Hook。在指定项目内处理新消息、Skill 路径和回复中链接的本地作品。纠正片段、审核记录及备份留在本机，脱敏可能遗漏秘密。请避开敏感项目。</p>`;
    dlg.querySelector("footer").innerHTML =
      (state.project ? btn("disconnect", "断开接入", "", "quiet") : cancel()) +
      btn("connect", "同意并保存", "Check", "primary");
  });
}
async function run(action, id) {
  const p = current();
  switch (action) {
    case "replaceRule":
      return preview({ ...form.data, resolution: "replace" });
    case "separate":
      return preview({ ...form.data, resolution: "separate" });
    case "startPair":
      return startPair();
    case "runPair":
      return runPair();
    case "backPair":
      return preview(previewData.args, previewData.trial, previewData.token);
    case "neighbors":
      return read(
        "neighbors",
        { preview: previewData.args, token: previewData.token },
        "正在本机比较原文…",
        (r) => {
          previewData.neighbors = r.matches;
          $("#neighbors").innerHTML = r.matches.length
            ? `<div class="risk">相似不代表冲突。需要替换时，先核对原句。${r.matches.map((m, i) => `<p>第 ${m.line} 行 · ${esc(m.scope)}<br>${esc(m.text)} ${m.anchor ? button("selectNeighbor", "预览替换这行", i) : ""}</p>`).join("")}</div>`
            : "<p>没有找到明显相近的指令，请自行核对语义。</p>";
          showEl($("#neighbors"));
        },
      );
    case "selectNeighbor": {
      const { line, anchor } = previewData.neighbors[+id];
      return preview({
        ...previewData.args,
        resolution: "replace",
        choice: { line, anchor },
      });
    }
    case "outcome":
      return showOutcome(Number(id));
    case "saveOutcome":
      return saveOutcome();
    case "removeOutcome":
      return commit(
        "remove_outcome",
        { ticket: state.metrics.last.ticket },
        () => {},
        () => toast("已撤销最近一次任务登记"),
      );
    case "home":
      savePlace();
      group = "pending";
      leaveDetail();
      page = "inbox";
      render(true);
      break;
    case "page":
      logTarget = null;
      navigate(id);
      refresh().catch(failRead);
      break;
    case "refresh":
      try {
        await refresh();
      } catch (e) {
        failRead(e);
      }
      break;
    case "filter":
      if (group === id && !missing) return;
      savePlace();
      group = id;
      leaveDetail();
      inbox({ reset: true });
      draftBar();
      break;
    case "pick": {
      if (mobile.matches) {
        jump(id);
        return;
      }
      if (p?.id === +id && !missing) break;
      missing = false;
      signal = signal === +id ? 0 : signal;
      position().id = +id;
      position().top = 0;
      inbox({ flash: true });
      chrome();
      break;
    }
    case "back":
      if (history.state?.detail) history.back();
      else returnList();
      break;
    case "locate":
      finishModal();
      clearToast();
      jump(id);
      break;
    case "switch":
      modal(
        "切换工作空间",
        "<p>两个空间的数据相互隔离。切换会清除本页的作品和未提交草稿，已有监听设置不变。切换到本机空间不会自动授权。</p>",
        btn(
          "demo",
          "演示空间",
          "FlaskConical",
          state.demo ? "primary" : "outline",
        ) +
          btn("local", "本机空间", "Lock", state.demo ? "outline" : "primary"),
      );
      break;
    case "local":
    case "demo": {
      if (action === workspace) return finishModal();
      return read("state", { workspace: action }, "正在打开…", (next) => {
        savePlace();
        finishModal();
        clearToast();
        alertBar();
        workspace = action;
        localStorage.setItem("trail-space", workspace);
        history.replaceState({ workspace }, "", location.pathname);
        group = "pending";
        page = "inbox";
        missing = detail = false;
        curTest = logTarget = null;
        works.clear();
        drafts.clear();
        signal = 0;
        state = next;
        shell();
        render(true);
      });
    }
    case "settings":
      return settings();
    case "scope":
      return modal(
        "接入所有 Codex 窗口",
        "<p>开启后，SkillTrail 会在服务运行时自动检查这台电脑上 Codex 各窗口的新消息，持续发现用户 Skill。不会补读历史或修改 Hooks。</p><p>本机模型会参考同一窗口最近 3 轮任务与最终答复的短摘录。上下文只在内存暂存，暂停即清除。候选纠正和 Skill 副本留在本机，可能包含敏感内容。每次写入都需确认。</p>",
        cancel() + btn("all", "开启全窗口", "Radar", "primary"),
      );
    case "autoFinal":
      return commit(
        "finals",
        { enabled: !state.live.finals },
        () => {},
        () => toast("已更新回复初筛设置"),
      );
    case "all":
    case "single":
    case "off":
    case "toggleLive":
      return commit(
        "thread",
        action === "toggleLive"
          ? { active: !state.live.active }
          : { scope: action, active: action !== "off" },
        undefined,
        () => toast(liveText()),
      );
    case "connect":
    case "disconnect":
      return commit(
        action,
        action === "connect"
          ? {
              project: $("#project").value,
              names: [
                ...document.querySelectorAll(".choices input:checked"),
              ].map((el) => el.value),
            }
          : {},
        undefined,
        () =>
          toast(
            action === "connect"
              ? "已保存，请在 Codex 中核对 Hook"
              : "已断开项目接入",
          ),
      );
    case "add":
      return editor("add");
    case "resume":
      return editor(id === "add" ? id : +id);
    case "discard":
      drafts.delete(id === "add" ? id : +id);
      draftBar();
      break;
    case "create": {
      const v = values();
      if (!v.text.trim() || v.text.length > 480)
        return invalid("feedback", "请输入 1–480 字的反馈");
      return commit(
        "ingest",
        v,
        () => drafts.delete("add"),
        (r) => {
          jump(r.id);
          const x = lookup(r.id);
          if (x)
            toast(
              (x.seen > 1 ? "相同建议已合并" : "已添加") +
                " · " +
                states[x.status] +
                " · 出现 " +
                x.seen +
                " 次",
            );
        },
      );
    }
    case "ignore":
    case "restore": {
      const restoring = action === "restore";
      return commit(
        action,
        { id: p.id, review_ms: elapsed(p.id) },
        () => {
          leaveDetail();
        },
        () => {
          toast(
            restoring ? "已恢复到待审核" : "已忽略，未写入",
            button("locate", restoring ? "查看建议" : "查看已忽略", p.id),
          );
          at(mobile.matches ? $(".row[aria-current=true]") : $("#reader"));
        },
      );
    }
    case "edit":
      return editor(p.id);
    case "approve": {
      const button = $("#detail [data-act=approve]");
      const review = button?._review;
      if (!review || !inlineMatch(p) || review.args.id !== p.id) return;
      button.disabled = true;
      previewData = review;
      try {
        return await applyPreview();
      } catch (e) {
        // A changed file needs a new visible preview and a fresh confirmation.
        button.outerHTML = btn("preview", "重新预览", "RefreshCw", "primary");
        const content = $("#detail .inline-change");
        if (content) {
          content.parentElement.open = true;
          content.textContent = "原预览已失效，请重新核对文件。";
        }
        throw e;
      }
    }
    case "preview":
      if (drafts.has(p.id)) return editor(p.id);
      return preview(ruleValues(p));
    case "backedit":
      return editor(form.id, form);
    case "edited":
      return preview(values());
    case "apply":
      return applyPreview();
    case "repreview":
      return preview(previewData.args);
    case "history":
    case "historyAll":
      logTarget = action === "history" ? p.id : null;
      navigate("log");
      break;
    case "undo":
      return preview({ op: "undo", id: +id });
    case "diff":
      modal("版本差异", "");
      return read("diff", { id: +id }, "正在读取…", (r) =>
        modal("版本差异", diff(r.diff), done(), "", true),
      );
    case "samples":
      modal("示例回放", "");
      return read("samples", { kind: p.kind }, "正在检查固定样例…", (r) =>
        modal(
          "示例回放",
          "<p>" +
            esc(state.policy[p.kind]) +
            " · 固定样例只验证检查器，不计入作品记录。</p>" +
            r.rows.map(sampleCard).join(""),
          done(),
          "",
          true,
        ),
      );
    case "testthis":
      curTest = p.id;
      navigate("tests");
      break;
    case "text":
    case "file": {
      const changed = work().source !== action;
      work().source = action;
      sourceInfo(changed);
      break;
    }
    case "remove":
      $("#file").value = "";
      sourceInfo(true);
      at($("#file"));
      break;
    case "fill":
      if ($("#artifact").value)
        return modal(
          "替换粘贴内容？",
          "<p>替换后无法恢复当前文字，已选文件会保留。</p>",
          cancel() + btn("replaceSample", "替换为示例", "", "primary"),
        );
    case "replaceSample": {
      const currentWork = work(),
        original = $("#artifact").value;
      const r = await api("samples", { kind: lookup(curTest).kind });
      if (
        work() !== currentWork ||
        $("#artifact").value !== original ||
        (action === "replaceSample" && !dlg.open)
      )
        return;
      finishModal();
      $("#artifact").value = r.rows[0].bad;
      sourceInfo(true);
      at($("#artifact"));
      break;
    }
    case "verify":
      return verify();
    case "rules":
      return modal(
        id,
        records("active")
          .filter((x) => x.target === id)
          .map(
            (x) =>
              `<section class="sample"><h3>${method(x)}</h3><p>${esc(x.rule)}</p>${button("locate", "打开规则", x.id)}</section>`,
          )
          .join("") || "<p>还没有已采纳的规则。</p>",
      );
    case "upgrade":
      if (state.demo) return preview({ op: "upgrade", target: id });
      return modal(
        "检查上游更新",
        `<h3>${pathOf(id)}</h3><label>公开 GitHub 文件链接<input id="url" type="url" value="${esc(state.skills.find((s) => s.name === id)?.source)}" placeholder="https://github.com/…/blob/main/SKILL.md"></label><p>只读取公开的 SKILL.md。请核对来源及不可信指令，不发送本机文件。</p>`,
        cancel() + button("readup", "获取并对比", id, "primary", "Download"),
        "#url",
      );
    case "readup":
      return preview({ op: "upgrade", target: id, source: $("#url").value });
    case "model":
      if (state.live && !state.qwen)
        return modal("需要本机 Qwen", installHelp(), done());
      return modal(
        "本地模型复核",
        state.live
          ? "<p>在本机使用离线 Qwen 模型判断这条反馈是否适合长期保留。结果只供参考，不修改文件。</p>"
          : '<p>需要本机运行 Ollama。只发送本条反馈和当前空间的技能名称给本机模型，请使用离线模型。</p><label>本地模型名<input id="model" value="qwen3:4b"></label>',
        cancel() + btn("ask", "获取复核建议", "Bot", "primary"),
      );
    case "ask":
      return read(
        "model",
        { id: p.id, model: $("#model")?.value || "offline" },
        "正在本机复核…",
        (r) => {
          modal(
            r.reusable ? "建议长期保留" : "建议仅本次使用",
            `<p>${esc(r.reason)}</p><div class="statement">${esc(r.rule)}</div><p>目标 · ${label(r)}</p>`,
            cancel() +
              (r.reusable
                ? btn("usemodel", "带入编辑", "Pencil", "primary")
                : ""),
          );
          dlg._review = r;
        },
      );
    case "usemodel": {
      const r = dlg._review;
      const data = ruleValues(p);
      return editor(p.id, {
        id: p.id,
        original: JSON.stringify(data),
        data: { ...data, target: r.target, rule: r.rule },
      });
    }
  }
}
document.addEventListener("compositionstart", () => (composing = true));
document.addEventListener("compositionend", () => (composing = false));
document.addEventListener(
  "keydown",
  (e) => {
    if ((e.isComposing || composing || e.keyCode === 229) && e.key === "Enter")
      e.stopImmediatePropagation();
  },
  true,
);
dlg.addEventListener("cancel", (e) => {
  e.preventDefault();
  if (!composing) closeModal();
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  e.preventDefault();
  const { act, id } = b.dataset;
  if (composing || writing) return;
  if (act === "close") {
    closeModal();
    return;
  }
  if (busy || (recovering && act !== "refresh")) return;
  busy = true;
  revision++;
  b.setAttribute("aria-busy", "true");
  if ($("#error")) $("#error").textContent = "";
  if (!recovering) alertBar();
  if (!dlg.open && act !== "refresh") clearToast();

  try {
    await run(act, id);
  } catch (err) {
    const msg = err.known
      ? err.message
      : "未能完成操作，请检查本机服务后重试。";
    if (dlg.open && $("#error")) {
      $("#error").textContent = msg;
      if (!dlg.querySelector("footer button:not([data-act=close])"))
        dlg.querySelector("footer").innerHTML = cancel();
    } else alertBar(msg, btn("refresh", "刷新", "", "link"));
  } finally {
    busy = false;
    b.removeAttribute("aria-busy");
  }
});
document.addEventListener("input", (e) => {
  const el = e.target;
  el.removeAttribute("aria-invalid");
  if (el.nextElementSibling?.classList.contains("problem"))
    el.nextElementSibling.remove();
  if (el.id === "search") search();
  if (el.id === "feedback")
    syncText($("#length"), el.value.length + " / 480 字");
  if (["artifact", "file"].includes(el.id)) sourceInfo(true);
});
document.addEventListener("change", (e) => {
  if (e.target.id === "kind") $("#custom").hidden = e.target.value !== "custom";
  if (e.target.id === "testSelect" && !writing) {
    curTest = +e.target.value;
    tests();
  }
});
let polling = false;
const canPoll = () =>
  !busy &&
  !recovering &&
  !dlg.open &&
  workspace === "local" &&
  page === "inbox" &&
  !document.hidden;
setInterval(async () => {
  if (polling || !canPoll()) return;
  const ticket = revision;
  polling = true;
  try {
    const next = await api("state");
    if (ticket === revision && canPoll()) {
      if ($("#alerts").dataset.poll) {
        alertBar();
        delete $("#alerts").dataset.poll;
      }
      if (JSON.stringify(next) !== JSON.stringify(state)) update(next);
    }
  } catch (e) {
    if (ticket === revision && canPoll()) {
      $("#alerts").dataset.poll = 1;
      failRead(e);
    }
  } finally {
    polling = false;
  }
}, 1800);
localStorage.setItem("trail-space", workspace);
history.replaceState({ workspace }, "", location.href);
refresh().catch(failRead);
