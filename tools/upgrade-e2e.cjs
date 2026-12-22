// Use a disposable Codex home. Link only model binaries and runtimes.
const { chromium } = require("playwright"),
  assert = require("node:assert/strict");
const fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  { spawn } = require("node:child_process");
const root = fs.mkdtempSync(path.join(os.tmpdir(), "trail-outcomes-"));
const out = process.argv[2] || root;
const cx = path.join(root, "fake-codex"),
  sessions = path.join(cx, "sessions/2026/01/01");
const installed =
  process.env.SKILLTRAIL_HOME || path.join(os.homedir(), ".skilltrail");
for (const n of ["models", "semantic", "engine"])
  fs.symlinkSync(path.resolve(installed, n), path.join(root, n), "dir");
fs.mkdirSync(sessions, { recursive: true });
fs.mkdirSync(path.join(root, "private"));
fs.writeFileSync(
  path.join(root, "private/windows.json"),
  JSON.stringify({ active: true }),
);
const file = path.join(cx, "skills/footnote/SKILL.md");
const original =
  "---\nname: footnote\ndescription: 书展简报页脚\n---\n\n# 交付\n\n输出一行文字，必须包含“仅供内部”。\n";
fs.mkdirSync(path.dirname(file), { recursive: true });
fs.writeFileSync(file, original);
const append = (text, role = "user") => {
  const payload = {
    type: "message",
    role,
    content: [{ type: role === "user" ? "input_text" : "output_text", text }],
  };
  if (role === "assistant") payload.phase = "final_answer";
  fs.appendFileSync(
    path.join(sessions, "trial.jsonl"),
    JSON.stringify({
      type: "response_item",
      timestamp: new Date().toISOString(),
      payload,
    }) + "\n",
  );
};
const server = spawn(
  "python3",
  [
    "-B",
    "-c",
    "from skilltrail import windows; windows.notify=lambda:None; import run; run.main()",
    "--home",
    root,
    "--port",
    "0",
    "--no-browser",
  ],
  {
    env: { ...process.env, HOME: root, CODEX_HOME: cx },
    stdio: ["ignore", "pipe", "inherit"],
  },
);
(async () => {
  let browser, p;
  try {
    const url = await new Promise((res, rej) => {
      server.stdout.once("data", (data) =>
        res(data.toString().trim().split(/\s+/)[1]),
      );
      server.on("exit", () => rej(Error("server failed")));
    });
    browser = await chromium.launch({
      executablePath: process.env.CHROME,
      headless: true,
    });
    p = await browser.newPage({
      viewport: { width: 1350, height: 910 },
      reducedMotion: "reduce",
    });
    p.setDefaultTimeout(7500);
    const q = (s) => p.locator(s),
      b = (name) => p.getByRole("button", { name, exact: true }).first(),
      c = async (name) => b(name).click();
    const shot = async (n) => {
      await p.waitForTimeout(220);
      await p.screenshot({ path: path.join(out, n + ".png") });
    };
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("request", (r) => {
      if (new URL(r.url()).origin !== new URL(url).origin)
        errors.push("nonlocal");
    });
    await p.goto(url);
    await q("#scope").filter({ hasText: "1 个 Skill" }).waitFor();
    append("请用 $footnote 生成书展简报页脚。");
    append("读者书展 · 仅供内部", "assistant");
    append("以后禁止出现“仅供内部”。");
    await b("核对冲突").waitFor({ timeout: 80000 });
    assert(!(await b("确认写入").count()));
    await c("核对冲突");
    await b("预览替换").waitFor();
    await shot("conflict");
    await c("预览替换");
    await b("确认写入").waitFor();
    assert.equal(fs.readFileSync(file, "utf8"), original);
    await c("对照两版");
    await q("#trial-task").fill("给一页书展简报写一句简短页脚。");
    await c("运行两版");
    await b("返回预览").waitFor({ timeout: 260000 });
    await p
      .getByText("同题对照结果", { exact: true })
      .waitFor({ timeout: 260000 });
    assert.equal(await q(".sample-text").count(), 2);
    assert.equal(fs.readFileSync(file, "utf8"), original);
    console.log("paired", await q("dialog .content").innerText());
    await shot("paired");
    await c("返回预览");
    await c("确认写入");
    await b("检查作品").waitFor();
    assert.equal(
      fs.readFileSync(file, "utf8"),
      original.replace("必须包含“仅供内部”。", "禁止出现“仅供内部”。"),
    );
    console.log(
      "PASS conflict, genuine offline pair, explicit single-line replacement",
    );
    await c("接入设置");
    await c("开启回复初筛");
    await q("dialog").waitFor({ state: "hidden" });
    append("请使用 $footnote 生成书展页脚。");
    append("展览手册 · 仅供内部", "assistant");
    await p.waitForTimeout(3000);
    await c("检查作品");
    await c("刷新");
    await q("#checks")
      .getByText(/最终回复/)
      .waitFor();
    await c("使用效果");
    await p.getByText(/还没有任务记录/).waitFor();
    for (const phase of ["before", "after"]) {
      await c("记录一次任务");
      await q("#phase").selectOption(phase);
      await q("#repeated").selectOption(phase === "before" ? "1" : "0");
      await q("#success").selectOption("1");
      await q("#corrections").fill(phase === "before" ? "1" : "0");
      await c("保存结果");
      await q("dialog").waitFor({ state: "hidden" });
    }
    await q(".outcome-row").nth(2).waitFor();
    await p.waitForTimeout(4500);
    await shot("metrics");
    for (const width of [390, 320, 1080]) {
      await p.setViewportSize({ width, height: 880 });
      assert(
        await p.evaluate(
          () =>
            document.documentElement.scrollWidth <= innerWidth &&
            document.querySelector("#body").scrollWidth <=
              document.querySelector("#body").clientWidth + 2,
        ),
      );
      if (width === 390) await shot("mobile");
    }
    await c("撤销这条记录");
    await q(".outcome-row").nth(2).waitFor({ state: "hidden" });
    await c("版本历史");
    await c("撤回");
    await c("确认撤回");
    await p.getByText("已撤回", { exact: true }).first().waitFor();
    assert.equal(fs.readFileSync(file, "utf8"), original);
    assert.deepEqual(errors, []);
    console.log(
      "PASS opt-in final checks, separate denominators, undo observation, mobile, exact restore",
    );
  } catch (e) {
    if (p) {
      console.error((await p.locator("body").innerText()).slice(-750));
      await p.screenshot({ path: path.join(out, "failure.png") });
    }
    throw e;
  } finally {
    if (browser) await browser.close();
    server.kill();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
