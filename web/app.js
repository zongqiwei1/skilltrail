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
};
let state,
  page = "inbox",
  group = "pending",
  selected,
  timer,
  draft,
  curTest,
  busy = false;
let workspace =
  localStorage.getItem("trail-space") === "local" ? "local" : "demo";
const dialog = $("#dialog");
function toast(msg) {
  clearTimeout(timer);
  $("#notice").textContent = msg;
  $("#notice").className = "on";
  timer = setTimeout(() => ($("#notice").className = ""), 4000);
}
async function api(cmd, args = {}) {
  const res = await fetch("/api", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Trail": $("meta[name=trail-token]").content,
    },
    body: JSON.stringify({ workspace, cmd, ...args }),
  });
  const body = await res.json();
  if (!res.ok) throw Error(body.error || "服务无法访问");
  return body;
}
const status = (r) =>
  `<span class="result ${r.status}" title="${esc(r.detail)}">${icon({ fail: "CircleAlert", pass: "CircleCheck", review: "CircleHelp" }[r.status], 15)}${{ fail: "未通过", pass: "通过", review: "需复核" }[r.status]}</span>`;
const avatar = (kind) =>
  `<span class="avatar ${kinds[kind][2]}">${icon(kinds[kind][0], 21)}</span>`;
const nick = (n) => esc(n || "未指定 Skill");
const targets = (sel, blank = true) =>
  `` +
  (blank ? '<option value="">请选择 Skill</option>' : "") +
  state.skills
    .map(
      (s) =>
        `<option value="${esc(s.name)}" ${sel === s.name ? "selected" : ""}>${esc(s.name)}</option>`,
    )
    .join("");
const active = () => state.proposals.filter((p) => p.status === "active");
const current = () => state.proposals.find((p) => p.id === selected);
const empty = (title, msg, action = "") =>
  `<div class="empty">${icon("Inbox", 36)}<h3>${title}</h3><p>${msg}</p>${action}</div>`;
const card = (n, title, inner) =>
  `<section class="box"><h2>${icon(n, 19)}${title}</h2>${inner}</section>`;
function modal(title, inner, foot = "") {
  dialog.innerHTML =
    `<div class="modalhead"><h2>${title}</h2>${btn("close", "", "X", "ico", 'aria-label="关闭"')}</div><div class="modalbody">${inner}<div role="alert" id="error"></div></div>` +
    (foot ? `<div class="modalfoot">${foot}</div>` : "");
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
function err(e) {
  let msg = e.message || String(e);
  if (dialog.open && $("#error")) $("#error").textContent = msg;
  else toast(msg);
}
function paint() {
  const count = state.proposals.filter((p) => p.status === "pending").length;
  $("#header").innerHTML =
    `<div class="top"><a href="#" class="brand" data-act="home"><img src="/mark.svg" width="32" height="32" alt="">SkillTrail</a>
 <nav>${Object.entries(pages)
   .map(([id, [ic, text]]) =>
     btn(
       "page",
       text + (id === "inbox" && count ? `<b>${count}</b>` : ""),
       ic,
       page === id ? "here" : "",
       `data-id="${id}"`,
     ),
   )
   .join("")}</nav>
 <div class="tools">${btn("switch", (state.demo ? "演示空间" : "本机空间") + icon("ChevronDown", 14), state.demo ? "FlaskConical" : "Lock", "space")}${btn("settings", "", "Settings", "ico", 'aria-label="接入设置" title="接入设置"')}</div></div>`;
  let subtitle = {
    inbox: state.demo
      ? "用模拟纠正体验 Skill 更新，所有变更只写入独立副本。"
      : "在写入 Skill 之前，核对适用范围和检查方式。",
    skills: "管理本地技能的规则和上游版本。每次写入都需要确认。",
    tests: "选择已采纳的规则，核验实际作品。文件只在本机处理。",
    log: "查看每次写入的差异，按时间倒序撤回同一技能的改动。",
  }[page];
  const buttons =
    btn(
      "refresh",
      "",
      "RefreshCw",
      "ico border",
      'aria-label="刷新" title="刷新"',
    ) +
    (page === "inbox"
      ? btn("add", "添加反馈", "Plus", "primary")
      : page === "skills"
        ? btn("settings", "接入 Codex", "SlidersHorizontal", "primary")
        : "");
  $("#main").innerHTML =
    `<div class="heading"><div><h1>${pages[page][1]}</h1><p>${subtitle}</p></div><div class="tools">${buttons}</div></div>
 ${{ inbox, skills, tests, log }[page]()}<footer>${icon("Lock", 14)}本地存储<span>·</span>${state.demo ? "仅含模拟数据" : state.project ? "已配置工作目录" : "尚未接入 Codex"}</footer>`;
}
async function refresh() {
  state = await api("state");
  paint();
}
function inbox() {
  let list = state.proposals.filter((p) => p.status === group);
  if (!list.some((p) => p.id === selected)) selected = list[0]?.id;
  const p = current();
  let left = `<aside><div class="filter">${Object.entries(states)
    .map(([s, label]) =>
      btn("filter", label, "", group === s ? "chosen" : "", `data-id="${s}"`),
    )
    .join(
      "",
    )}</div><div class="list">${list.map((x) => `<button class="row ${x.id === selected ? "selected" : ""}" data-act="pick" data-id="${x.id}">${avatar(x.kind)}<span class="grow"><b>${esc(kinds[x.kind][1])}</b><code>${nick(x.target)}</code></span>${icon("ChevronRight", 16)}</button>`).join("") || '<p class="muted">暂无记录</p>'}</div>
 <div class="asidefoot">${icon("Radar", 16)}${state.demo ? "模拟事件 · 4 个场景" : state.project ? "已配置 Codex 事件" : "尚未接入事件"}${btn("settings", "设置", "", "text")}</div></aside>`;
  let detail = !p
    ? empty(
        "这里暂时没有建议",
        state.demo
          ? "试试添加一条新的工作偏好。"
          : "选择需要接入的项目和 Skill，或先手动添加一条反馈。",
        btn(
          state.demo ? "add" : "settings",
          state.demo ? "添加反馈" : "接入 Codex",
          "Plus",
          "primary",
        ),
      )
    : `<article><div class="panelHead"><div>${dot(states[p.status], p.status)}<span class="small">${state.demo ? "示例反馈" : times(p.created)} · ${esc(p.engine)}${p.seen > 1 ? " · 出现 " + p.seen + " 次" : ""}</span></div>${group === "pending" ? btn("model", "本地模型复核", "Sparkles", "text") : ""}</div>
 <h2 class="subject">${esc(kinds[p.kind][1])}</h2>
 <blockquote>${icon("Quote", 18)}<span>${esc(p.quote)}</span></blockquote>
 <div class="target"><div class="grow"><span class="label">建议更新</span><div class="name">${icon("Layers")}${nick(p.target)}</div></div><div class="hint">${esc(p.basis)}</div></div>
 <div class="subhead"><span>${group === "active" ? "已采纳的规则" : "拟写入的规则"}</span>${group === "pending" ? btn("edit", "编辑", "Pencil", "text") : ""}</div>
 <div class="snippet"><div>${icon("FileCode", 16)} SKILL.md <span>${group === "active" ? "已写入" : "新增 1 条"}</span></div><div class="addline"><b>+</b><span>${esc(p.rule)}</span></div></div>
 ${p.kind === "custom" ? "<p>检查条件 · " + (p.forbidden ? "不能出现" : "必须包含") + "「" + esc(p.pattern) + "」</p>" : ""}
 <div class="evaluation">${icon("ShieldCheck", 21)}<div class="grow"><b>${esc(state.policy[p.kind])}</b><p>${["review", "custom"].includes(p.kind) ? "可在采纳后核对作品" : "用固定正反例查看检查依据"}</p></div>${["review", "custom"].includes(p.kind) ? "" : btn("samples", "运行示例", "Play", "border")}</div>
 <div class="actions">${group === "pending" ? btn("ignore", "忽略", "", "quiet") + btn("preview", "预览并采纳", "Check", "primary") : group === "ignored" ? btn("restore", "恢复到待审核", "Undo2", "border") : btn("testthis", "检查作品", "ShieldCheck", "primary") + btn("history", "查看历史", "History", "border")}</div></article>`;
  return `<div class="split">${left}<div class="panel">${detail}</div></div>`;
}
function skills() {
  return `<div class="cards">${
    state.skills
      .map((s) => {
        let rules = active().filter((p) => p.target === s.name);
        return `<section class="box"><div class="line">${avatar(state.proposals.find((p) => p.target === s.name)?.kind || "review")}<h2>${nick(s.name)}</h2></div><p>${esc(s.description)}</p><p>${rules.length} 条已采纳规则 ${state.project && state.enabled.includes(s.name) ? " · 已接入" : ""}</p>
 <div class="tools">${btn("rules", "查看规则", "BookOpen", "border", `data-id="${esc(s.name)}"`)}${btn("upgrade", state.demo ? "模拟上游更新" : "检查上游更新", "GitBranch", "text", `data-id="${esc(s.name)}"`)}</div></section>`;
      })
      .join("") ||
    empty(
      "还没有接入 Skill",
      "选择本机上要管理的目录。",
      btn("settings", "接入 Codex", "Plus", "primary"),
    )
  }</div>`;
}
function tests() {
  let rules = active(),
    target = rules.find((p) => p.id === curTest) || rules[0];
  curTest = target?.id;
  const details = {
    title: "Markdown 标题或 PPTX 标题占位符。只筛查短主题，人工确认含义。",
    decimal: "首行摘要，使用 1–5 行两列 CSV，例如「参赛人数,200」。",
    viewport: "静态 HTML。只检查 viewport 和部分固定宽度，页面脚本不会执行。",
    sections: "检查 UTF-8 文档是否提到背景、方案和指标。",
    custom: "按指定原文检查 UTF-8 文件。",
    review: "此规则需人工复核，暂不支持自动判定。",
  };
  return (
    card(
      "ShieldCheck",
      "检查作品",
      !target
        ? empty(
            "先采纳一条规则",
            "在建议收件箱预览后确认写入。",
            btn("home", "打开收件箱", "Inbox", "primary"),
          )
        : `<label>选择规则<select id="testSelect">${rules.map((p) => `<option value="${p.id}" ${curTest === p.id ? "selected" : ""}>${nick(p.target)} · ${esc(p.rule.slice(0, 45))}</option>`).join("")}</select></label>
 <p>${esc(target.rule)}</p><p>${details[target.kind]}${target.kind === "custom" ? esc((target.forbidden ? " 禁用" : " 必含") + "「" + target.pattern + "」") : ""}</p>
 ${target.kind === "review" ? "" : `<label>选择文件（最大 4 MB）<input type="file" id="file"></label><label>或粘贴作品片段<textarea id="artifact" placeholder="粘贴文本、Markdown、HTML 或 CSV"></textarea></label><div class="tools">${btn("verify", "开始检查", "Play", "primary")}${target.kind !== "custom" ? btn("fill", "填入示例", "", "border") : ""}</div>`}`,
    ) +
    card(
      "History",
      "最近 100 项结果",
      state.checks
        .map(
          (c) =>
            `<div class="logline">${status(c)}<div class="grow"><b>${nick(c.name)}</b><p>${esc(c.detail)}</p></div><small>${times(c.created)}</small></div>`,
        )
        .join("") || "<p>尚未检查作品。运行示例不会计入这里。</p>",
    )
  );
}
function log() {
  return `<div class="box">${
    state.history
      .map(
        (
          h,
        ) => `<div class="logline"><span class="avatar green">${icon("GitBranch")}</span><div class="grow"><b>${nick(h.name)}</b><p>${esc(h.title)} · ${times(h.created)}</p></div>
 ${btn("diff", "差异", "GitCompare", "text", `data-id="${h.id}"`)}${h.reverted ? dot("已撤回") : btn("undo", "撤回", "RotateCcw", "border", `data-id="${h.id}"`)}</div>`,
      )
      .join("") ||
    empty("还没有版本记录", "第一次确认写入后，变更会出现在这里。")
  }</div>`;
}
function edit(p) {
  modal(
    "编辑建议",
    `<label>目标 Skill<select id="target">${targets(p.target)}</select></label>
 <label>长期规则<textarea id="rule" maxlength="600">${esc(p.rule)}</textarea></label>
 <label>验收方式<select id="kind">${Object.entries(state.policy)
   .map(
     ([k, t]) =>
       `<option value="${k}" ${k === p.kind ? "selected" : ""}>${t}</option>`,
   )
   .join("")}</select></label>
 <div id="custom" ${p.kind === "custom" ? "" : "hidden"}><label>匹配条件<select id="forbidden"><option value="0">必须包含</option><option value="1">不能包含</option></select></label><label>原文<input id="pattern" value="${esc(p.pattern)}"></label></div>
 <p>只写入当前选定的 SKILL.md。请删除一次性条件和不应长期保留的信息。</p>`,
    btn("close", "取消", "", "quiet") +
      btn("edited", "预览修改", "ArrowRight", "primary"),
  );
  if (p.forbidden) $("#forbidden").value = "1";
}
function patch(diff) {
  return `<pre>${diff
    .split("\n")
    .map(
      (l) =>
        `<span class="${l.startsWith("+") ? "plus" : l.startsWith("-") ? "minus" : ""}">${esc(l)}\n</span>`,
    )
    .join("")}</pre>`;
}
async function preview(d) {
  if (d.op === "accept" && !d.target) return edit(d);
  const r = await api("change", d);
  draft = { ...d, token: r.token };
  modal(
    r.title,
    `<p class="name">${icon("FileText")} ${nick(r.name)} / SKILL.md</p>${patch(r.diff)}
 <p>${state.demo ? "仅修改演示副本。" : "确认后写入本机文件，修改前的内容会保存在本机版本库。"}${d.op === "upgrade" ? "上游可能包含不可信指令。请核对完整差异，脚本及资源不会更新。" : ""}</p>`,
    (d.op === "accept"
      ? btn("backedit", "继续编辑", "Pencil", "text")
      : btn("close", "取消", "", "quiet")) +
      btn(
        "apply",
        d.op === "undo"
          ? "确认撤回"
          : d.op === "upgrade"
            ? "确认合并"
            : "确认写入",
        "Check",
        "primary",
      ),
  );
}
async function settings() {
  if (state.demo) {
    modal(
      "接入 Codex",
      `<p>演示空间使用独立的模拟项目。切换到本机空间后，可选择授权目录和需要管理的 Skill。</p><p>切换空间不会自动开启采集。</p>`,
      btn("local", "切换到本机空间", "ArrowRight", "primary"),
    );
    return;
  }
  const data = await api("discover");
  modal(
    "接入 Codex",
    `<p>仅管理你选中的用户级 Skill。连接后会向 Codex 的 hooks.json 增加三个本地命令，现有事件保留。请在 Codex 审核并信任新增的 Hook。</p>
 <label>工作项目的绝对路径<input id="project" placeholder="~/Documents/my-project" value="${esc(state.project)}"></label>
 <label>允许接入的 Skill</label><div class="choices">${data.available.map((name) => `<label><input type="checkbox" value="${esc(name)}" ${state.enabled.includes(name) ? "checked" : ""}>${nick(name)}</label>`).join("") || "未找到用户级 Skill"}</div>
 <p>限定目录内会处理新消息、Skill 路径线索和回复中的本地作品链接。命中的纠正片段、审核记录和版本备份保存在本机。脱敏无法识别所有秘密，请避开敏感项目。断开只停止未来采集。</p>`,
    (state.project ? btn("disconnect", "断开接入", "", "quiet") : "") +
      btn("connect", "同意并保存", "Check", "primary"),
  );
}
async function run(action, id) {
  let p = current();
  switch (action) {
    case "home":
      page = "inbox";
      group = "pending";
      paint();
      break;
    case "close":
      dialog.close();
      break;
    case "page":
      page = id;
      await refresh();
      break;
    case "refresh":
      await refresh();
      toast("已刷新");
      break;
    case "filter":
      group = id;
      selected = null;
      paint();
      break;
    case "pick":
      selected = +id;
      paint();
      if (innerWidth < 760) $(".panel").scrollIntoView({ behavior: "smooth" });
      break;
    case "switch":
      modal(
        "切换工作空间",
        `<p>两套数据相互隔离。本机空间需单独授权后才会开始接收事件。</p>`,
        btn(
          "demo",
          "演示空间",
          "FlaskConical",
          state.demo ? "primary" : "border",
        ) + btn("local", "本机空间", "Lock", state.demo ? "border" : "primary"),
      );
      break;
    case "local":
    case "demo":
      workspace = action;
      localStorage.setItem("trail-space", workspace);
      page = "inbox";
      group = "pending";
      selected = null;
      dialog.close();
      await refresh();
      break;
    case "settings":
      await settings();
      break;
    case "connect":
      await api("connect", {
        project: $("#project").value,
        names: [...document.querySelectorAll(".choices input:checked")].map(
          (x) => x.value,
        ),
      });
      dialog.close();
      await refresh();
      toast("回到 Codex 审核新增的 Hook，开启新会话");
      break;
    case "disconnect":
      await api("disconnect");
      dialog.close();
      await refresh();
      toast("已移除 SkillTrail 的事件配置");
      break;
    case "add":
      modal(
        "添加反馈",
        `<label>关联 Skill<select id="target">${targets("")}</select></label><label>需要改进的地方<textarea id="feedback" maxlength="480" placeholder="描述希望在之后任务中复用的要求"></textarea></label><p>没有匹配项时，可在审核时指定目标并配置文字检查。</p>`,
        btn("close", "取消", "", "quiet") +
          btn("create", "加入待审核", "Plus", "primary"),
      );
      break;
    case "create": {
      if (!$("#feedback").value.trim()) throw Error("请先输入反馈");
      let data = await api("ingest", {
        target: $("#target").value,
        text: $("#feedback").value,
      });
      dialog.close();
      selected = data.id;
      group = "pending";
      await refresh();
      const entry = state.proposals.find((p) => p.id === data.id);
      if (entry) {
        group = entry.status;
        selected = entry.id;
        paint();
        if (entry.seen > 1) toast("相同建议已合并");
      }
      break;
    }
    case "ignore":
    case "restore":
      await api(action, { id: selected });
      await refresh();
      toast(action === "ignore" ? "已忽略，可在已忽略列表恢复" : "已恢复");
      break;
    case "edit":
      edit(p);
      break;
    case "backedit":
      edit(draft);
      break;
    case "preview":
      await preview({
        id: p.id,
        op: "accept",
        kind: p.kind,
        rule: p.rule,
        target: p.target,
        pattern: p.pattern,
        forbidden: !!p.forbidden,
      });
      break;
    case "edited":
      if (!$("#target").value) throw Error("请先选择目标 Skill");
      await preview({
        op: "accept",
        id: selected,
        target: $("#target").value,
        rule: $("#rule").value,
        kind: $("#kind").value,
        pattern: $("#pattern").value,
        forbidden: $("#forbidden").value === "1",
      });
      break;
    case "apply": {
      await api("change", { ...draft, apply: true });
      dialog.close();
      if (draft.op === "accept") {
        group = "active";
        selected = draft.id;
      }
      await refresh();
      toast(draft.op === "undo" ? "已撤回变更" : "已保存，可在版本历史撤回");
      break;
    }
    case "history":
      page = "log";
      paint();
      break;
    case "samples": {
      let rows = (await api("samples", { kind: p.kind })).rows;
      modal(
        "示例回放",
        `<p>${esc(state.policy[p.kind])} · 这组固定输入用于验证检查器，不代表模型实际进步。</p>` +
          rows
            .map(
              (x) =>
                `<h3>${esc(x.name)}</h3>` +
                [
                  ["bad", "原始样例", "before"],
                  ["good", "修订样例", "after"],
                ]
                  .map(
                    ([key, label, test]) =>
                      `<div class="line">${label}${status(x[test])}</div><pre>${esc(x[key])}</pre><p>${esc(x[test].detail)}</p>`,
                  )
                  .join(""),
            )
            .join(""),
        btn("close", "完成", "Check", "primary"),
      );
      break;
    }
    case "testthis":
      curTest = p.id;
      page = "tests";
      paint();
      break;
    case "fill": {
      let rows = (
        await api("samples", {
          kind: state.proposals.find((p) => p.id === curTest).kind,
        })
      ).rows;
      $("#artifact").value = rows[0].bad;
      $("#file").value = "";
      break;
    }
    case "verify": {
      const f = $("#file").files[0] || new Blob([$("#artifact").value]);
      if (!f.size || f.size > 4194304)
        throw Error("请选择 4 MB 以内的作品或输入内容");
      let bytes = new Uint8Array(await f.arrayBuffer()),
        raw = "";
      for (let i = 0; i < bytes.length; i += 16000)
        raw += String.fromCharCode(...bytes.subarray(i, i + 16000));
      let r = await api("verify", { id: curTest, data: btoa(raw) });
      await refresh();
      modal(
        "本次检查",
        status(r) + `<p>${esc(r.detail)}</p>`,
        btn("close", "完成", "Check", "primary"),
      );
      break;
    }
    case "rules":
      modal(
        nick(id),
        active()
          .filter((x) => x.target === id)
          .map(
            (x) => `<h3>${esc(state.policy[x.kind])}</h3><p>${esc(x.rule)}</p>`,
          )
          .join("") || "<p>还没有通过 SkillTrail 采纳的规则。</p>",
      );
      break;
    case "diff":
      modal("历史变更", patch((await api("diff", { id: +id })).diff));
      break;
    case "undo":
      await preview({ op: "undo", id: +id });
      break;
    case "upgrade": {
      if (state.demo) {
        await preview({ op: "upgrade", target: id });
        break;
      }
      const s = state.skills.find((s) => s.name === id);
      modal(
        "读取上游版本",
        `<label>公开 GitHub 上的 SKILL.md 链接<input id="url" value="${esc(s.source)}" placeholder="https://github.com/org/repo/blob/main/skill/SKILL.md"></label>
   <p>只下载这个公开文件，不上传本地内容。请核实作者和项目。保留 SkillTrail 附加的规则，源文件有独立改动时暂停合并。</p>`,
        btn(
          "readup",
          "获取并对比",
          "Download",
          "primary",
          `data-id="${esc(id)}"`,
        ),
      );
      break;
    }
    case "readup":
      await preview({ op: "upgrade", target: id, source: $("#url").value });
      break;
    case "model":
      modal(
        "本地模型复核",
        `<p>可选功能。需要本机运行 Ollama。仅将这条反馈和当前空间的技能名称交给本机模型。请使用离线模型。</p><label>本地模型名<input id="model" value="qwen3:4b"></label>`,
        btn("ask", "获取复核建议", "Sparkles", "primary"),
      );
      break;
    case "ask": {
      let obj = await api("model", { id: selected, model: $("#model").value });
      if (!dialog.open) break;
      modal(
        obj.reusable ? "建议长期保留" : "建议仅本次使用",
        `<p>${esc(obj.reason)}</p><blockquote>${esc(obj.rule)}</blockquote><p>目标 · ${nick(obj.target)}</p>`,
        btn("close", "关闭", "", "quiet") +
          (obj.reusable
            ? btn("usemodel", "带入编辑", "Pencil", "primary")
            : ""),
      );
      draft = { ...p, rule: obj.rule, target: obj.target };
      break;
    }
    case "usemodel":
      edit(draft);
      break;
  }
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  e.preventDefault();
  if (busy) return;
  busy = true;
  document.body.classList.add("working");
  b.setAttribute("aria-busy", "true");
  try {
    if ($("#error")) $("#error").textContent = "";
    await run(b.dataset.act, b.dataset.id);
  } catch (ex) {
    err(ex);
  } finally {
    busy = false;
    document.body.classList.remove("working");
    b.removeAttribute("aria-busy");
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "kind") $("#custom").hidden = e.target.value !== "custom";
  if (e.target.id === "testSelect") {
    curTest = +e.target.value;
    paint();
  }
});
setInterval(async () => {
  if (
    !busy &&
    !dialog.open &&
    workspace === "local" &&
    page === "inbox" &&
    !document.hidden
  ) {
    try {
      let next = await api("state");
      if (
        !busy &&
        !dialog.open &&
        workspace === "local" &&
        page === "inbox" &&
        JSON.stringify(next) !== JSON.stringify(state)
      ) {
        state = next;
        paint();
      }
    } catch {}
  }
}, 8000);
refresh().catch(err);
