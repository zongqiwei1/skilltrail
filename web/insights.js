"use strict";

// Clock counts the selected pending suggestion only while the page is foregrounded.
const watch = { id: null, start: 0, elapsed: 0 };
function trackReview(id) {
  const now = performance.now();
  if (watch.start) watch.elapsed += Math.min(60000, now - watch.start);
  if (watch.id !== id) watch.elapsed = 0;
  watch.id = id;
  watch.start = id && !document.hidden ? now : 0;
}
function elapsed(id) {
  if (watch.id !== id) return null;
  trackReview(id);
  return Math.round(watch.elapsed) || null;
}
document.addEventListener("visibilitychange", () => trackReview(watch.id));
setInterval(() => {
  if (watch.start) trackReview(watch.id);
}, 25000);

function related(a) {
  return `<div class="risk"><strong>${esc(a.reason)}</strong>
  ${a.matches.map((x) => `<p>${x.line} 行${x.scope ? " · " + esc(x.scope) : ""}<br>${esc(x.text)}</p>`).join("")}
  ${a.count > a.matches.length ? "另有 " + (a.count - a.matches.length) + " 处相关内容。" : ""}
  ${!a.canReplace && !a.duplicate && !a.canSeparate ? "涉及多项要求或长段落，无法安全替换整行。请细化新规则，或在原文件中整合。" : ""}
 </div>`;
}
function resolvePlan(d, r) {
  const a = r.assessment;
  modal(
    a.duplicate ? "已有这条规则" : "先核对已有要求",
    `<div class="target">${pathOf(r.name)}</div>${related(a)}<p>拟写入</p><div class="statement">${esc(d.rule)}</div><p>${a.canReplace ? "请先核对适用条件。下一步预览原位置的修改，确认后才写入。" : "尚未写入任何内容。"}</p>`,
    btn("backedit", "继续编辑", "Pencil", "link") +
      (a.canSeparate
        ? btn("separate", "适用范围不同，分别保留", "", "outline")
        : "") +
      (a.canReplace
        ? btn("replaceRule", "预览替换", "GitCompare", "primary")
        : done()),
    "",
    true,
  );
}
const outcomes = {
  improved: "目标检查 · 原版未通过，拟改版通过",
  same: "两版均通过目标检查",
  regression: "有原本通过的检查退步了",
  failed: "两版均未满足目标",
  review: "还需要人工判断",
  truncated: "生成被截断，不能下结论",
};
function installHelp() {
  return `<div class="setup-help"><strong>本机组件</strong>
 <p>MiniLM 检索　${state.retrieval ? "已安装" : "未配置"}<br>Qwen 生成与对照　${state.qwen ? "已安装" : "未配置"}</p>
 <details ${!state.retrieval && !state.qwen ? "open" : ""}><summary>怎样安装？</summary>
 <p>在项目文件夹打开终端。仅启用语义匹配可运行第一条，若要生成两版作品，再运行第二条。首次安装需要下载公开模型，完成后重启服务。</p>
 <pre>python3.12 tools/install_semantic.py
python3.12 tools/install_qwen.py</pre>
 <small>使用自定义数据目录时，请带上与启动命令相同的 --home 参数。</small></details></div>`;
}

function startPair() {
  if (!state.qwen)
    return modal(
      "需要本机 Qwen",
      installHelp(),
      btn("repreview", "返回预览", "", "primary"),
    );
  modal(
    "同一个任务，两版 Skill",
    `<p>用本机 Qwen 和相同生成参数，分别执行原文和待确认的完整版本。不写入 Skill，不运行外部工具。请使用虚构的短文本任务。</p>
  <label>测试任务<textarea id="trial-task" maxlength="2000" placeholder="例如，给书店写一张两本书的收据"></textarea></label>
  <div class="twocol"><label>仍需保留的文字（可选）<input id="guard" maxlength="120" placeholder="例如，书店名称"></label>
  <label>不能出现的文字（可选）<input id="exclude" maxlength="120"></label></div>
  <small>对照会一并检查同一 Skill 中仍生效的已采纳规则。任务和输出只在本次查看时显示，本机仅保存结果摘要。输出限 224 个词元，最长等待 4 分钟。</small>`,
    btn("repreview", "返回预览", "", "quiet") +
      btn("runPair", "运行两版", "Play", "primary"),
    "#trial-task",
    true,
  );
}
async function runPair() {
  const task = $("#trial-task").value.trim();
  if (!task) return invalid("trial-task", "请输入同一份测试任务");
  const draft = previewData;
  await read(
    "pair",
    {
      task,
      guard: $("#guard").value,
      exclude: $("#exclude").value,
      preview: draft.args,
      token: draft.token,
    },
    "两版都在本机生成，请稍候…",
    (result) => {
      const bad = ["regression", "failed", "truncated"].includes(
        result.verdict,
      );
      draft.trial = result.verdict;
      modal(
        "同题对照结果",
        `<div class="${bad ? "risk" : "statement"}"><strong>${outcomes[result.verdict]}</strong><br>${result.regressions} 项保留条件退步，${result.unresolved} 项未通过或待核对</div>
    <p>${esc(task)}</p><div class="twocol">${result.outputs.map((o, i) => `<section><b>${i ? "拟改版" : "原版"}</b><pre class="sample-text">${esc(o.text)}${!o.complete ? "\n（已截断）" : ""}</pre></section>`).join("")}</div>
    ${result.rows.map((r, i) => `<div class="trial-line"><b>${i ? "保留条件" : "目标规则"} · ${esc(r.label)}</b><div>原版 ${status(r.before)}　→　拟改版 ${status(r.after)}</div><small>${esc(r.after.detail)}</small></div>`).join("")}
    <p>本次只比较文本样本。真实任务是否改善，请在「使用效果」单独记录。</p>`,
        btn("backedit", "修改规则", "Pencil", "link") +
          btn("startPair", "再测一次", "", "outline") +
          btn("backPair", "返回预览", "", "primary"),
        "",
        true,
      );
      refresh().catch(failRead);
    },
  );
}
function pct(n, d) {
  return d ? (d < 5 ? n + " / " + d : Math.round((100 * n) / d) + "%") : "—";
}
function ratio(n, d) {
  return d < 5 && d
    ? n + " / " + d
    : d
      ? `${n}/${d} · ${pct(n, d)}`
      : "暂无样本";
}
function measurePage() {
  const m = state.metrics;
  if (!m) return empty("请刷新工作台", "重启服务后查看使用效果。");
  const act = m.decisions,
    versions = m.versions,
    tasks = m.periods;
  const active = records("active").length;
  const sums = (phase) =>
    tasks
      .filter((t) => t.phase === phase)
      .reduce(
        (a, t) => ({
          n: a.n + t.n,
          success: a.success + t.success,
          repeated: a.repeated + t.repeated,
          corrections: a.corrections + t.corrections,
        }),
        { n: 0, success: 0, repeated: 0, corrections: 0 },
      );
  const after = sums("after");
  const trialCount = m.trials.reduce((n, t) => n + t.n, 0);
  const taskLine = (t) =>
    t
      ? `<div class="outcome-row"><span>${t.phase === "before" ? "修改前" : "修改后"}</span><span>${t.n}</span><span>${ratio(t.repeated, t.n)}</span><span>${ratio(t.success, t.n)}</span><span>${t.corrections}</span></div>`
      : "";
  return `<div class="measurement sheet"><div class="line"><h2>${state.demo ? "演示记录" : "任务结果"}</h2>${active ? btn("outcome", "记录一次任务", "Plus", "primary") : btn("home", "打开收件箱", "Inbox", "outline")}</div>
 <p class="dim">${state.demo ? "仅用于体验，数据与本机空间完全隔离。" : "只统计手动登记的任务。样本不足 5 条时只展示计数，不能据此推断整体表现。"}</p>
 <div class="measures">
 ${[
   [
     "同类错误复发率",
     pct(after.repeated, after.n),
     `修改后 ${after.repeated} / ${after.n} 次`,
   ],
   [
     "任务成功率",
     pct(after.success, after.n),
     `修改后 ${after.success} / ${after.n} 次`,
   ],
   ["累计纠正", after.n ? after.corrections + " 次" : "—", "修改后人工记录"],
 ]
   .map(
     ([k, v, n]) =>
       `<div><span>${k}</span><strong>${v}</strong><small>${n}</small></div>`,
   )
   .join("")}
 </div>
 <h3>按同一条规则比较</h3>
 ${
   tasks.length
     ? Array.from(new Set(tasks.map((t) => t.history)))
         .map((id) => {
           const v = tasks.filter((t) => t.history === id),
             p = lookup(v[0].proposal),
             h = state.history.find((x) => x.id === id);
           return `<section class="results"><b>${esc(h?.name)}　·　版本 ${id} ${h?.reverted ? "（已撤回）" : ""}</b><p>${esc(p?.status === "active" && !h?.reverted ? p.rule : v[0].label)}</p>
 <div class="outcome-row head"><span>时期</span><span>任务</span><span>复发</span><span>成功</span><span>纠正次数</span></div>
 ${taskLine(v.find((t) => t.phase === "before"))}${taskLine(v.find((t) => t.phase === "after"))}
 ${v.length < 2 ? "<small>缺少一个时期的样本，暂时无法比较。</small>" : ""}</section>`;
         })
         .join("")
     : `<p class="quiet-note">还没有任务记录。采纳后，对同类任务各记录一次修改前和修改后的实际结果。不要把同一个任务重复登记。</p>`
 }
 ${m.last ? `<p><small>最近录入 · 版本 ${m.last.history} · ${m.last.phase === "before" ? "修改前" : "修改后"} · ${times(m.last.created)}</small>　${btn("removeOutcome", "撤销这条记录", "Undo2", "link")}</p>` : ""}
 <h3>审核与维护</h3>
 <div class="lines">
 <p>采纳率 <b>${ratio(act.adopted, act.n)}</b></p>
 <p>平均前台审核时间 <b>${act.timed ? (act.ms / act.timed / 1000).toFixed(1) + " 秒 · " + act.timed + " 次" : "暂无计时"}</b></p>
 <p>规则写入撤回率 <b>${ratio(versions.reverted, versions.n)}</b></p></div>
 <small>采纳率按升级后的采纳和忽略操作计算。计时从打开本条建议开始，切换后重新计时，含等待时间。撤回率按全部规则写入次数计算，含历史版本。</small>
 <h3>同题对照与作品检查</h3>
 <p class="dim">与真实任务分开计数。对照只反映离线 Qwen 当次生成的表现。</p>
 <div class="lines">${trialCount ? m.trials.map((r) => `<p>${outcomes[r.verdict]} <b>${r.n} 次</b></p>`).join("") : "<p>尚未运行同题对照。可从待审核建议的写入预览开始。</p>"}
 ${m.checks.map((r) => `<p>作品检查　${status(r)}<b>${r.n} 次</b></p>`).join("")}</div></div>`;
}

function showOutcome(selected) {
  const rules = records("active");
  const opts = rules
    .map(
      (p) =>
        `<option value="${p.id}" ${p.id === selected ? "selected" : ""}>${label(p)} · ${esc(p.rule.slice(0, 50))}</option>`,
    )
    .join("");
  modal(
    "记录一次适用任务",
    `<p>一次任务只登记一次，选最重要的规则。修改前可补录已知结果，修改后请确认本次实际使用了新版。没有独立判断依据时，请暂不记录。</p>
 <label>对应规则<select id="which">${opts}</select></label>
 <label>使用的版本<select id="phase"><option value="after">修改后</option><option value="before">修改前</option></select></label>
 <div class="twocol"><label>同一问题再次出现？<select id="repeated"><option value="">请选择</option><option value="0">没有</option><option value="1">有</option></select></label>
 <label>任务最终完成？<select id="success"><option value="">请选择</option><option value="1">是</option><option value="0">否</option></select></label></div>
 <label>本次纠正了几次？<input id="corrections" type="number" inputmode="numeric" min="0" max="999" placeholder="没有纠正填 0"></label>
 <small>只记录结果和次数。任务文本、作品和聊天内容均无需提供。</small>`,
    cancel() + btn("saveOutcome", "保存结果", "Check", "primary"),
    "#which",
  );
  dlg.dataset.ticket = crypto.randomUUID().replaceAll("-", "");
}
async function saveOutcome() {
  const id = +$("#which").value,
    h = state.history.find((h) => h.proposal === id && !h.reverted);
  if (!h) return invalid("which", "无法找到当前规则的写入版本");
  for (const field of ["repeated", "success"])
    if (!$("#" + field).value) return invalid(field, "请选择本次结果");
  const times = $("#corrections").value;
  if (!/^\d{1,3}$/.test(times))
    return invalid("corrections", "请输入 0–999 的整数");
  return commit(
    "outcome",
    {
      id,
      version: h.id,
      phase: $("#phase").value,
      repeated: $("#repeated").value === "1",
      success: $("#success").value === "1",
      corrections: Number(times),
      ticket: dlg.dataset.ticket,
    },
    () => {},
    () => {
      navigate("metrics");
      toast("任务结果已保存");
    },
  );
}
