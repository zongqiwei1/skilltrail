// Optional offline integration test. Read installed model assets only, never personal sessions.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "trail-context-"));
const real =
  process.env.SKILLTRAIL_HOME || path.join(os.homedir(), ".skilltrail");
const codex = path.join(tmp, "fake-codex");
const sessions = path.join(codex, "sessions/2026/01/01");
const file = (key) => path.join(codex, "skills", key, "SKILL.md");
const before = {};
const feedback = "以后图表都要标注统计口径。";

function append(key, text, role = "user") {
  const payload = {
    type: "message",
    role,
    content: [{ type: role === "user" ? "input_text" : "output_text", text }],
  };
  if (role === "assistant") payload.phase = "final_answer";
  const record = {
    type: "response_item",
    timestamp: new Date().toISOString(),
    payload,
  };
  fs.appendFileSync(
    path.join(sessions, key + ".jsonl"),
    JSON.stringify(record) + "\n",
  );
}

(async () => {
  for (const key of ["engine", "models", "semantic"]) {
    const from = path.resolve(real, key);
    assert(fs.existsSync(from), "Install local Qwen and MiniLM first.");
    fs.symlinkSync(from, path.join(tmp, key), "dir");
  }
  fs.mkdirSync(sessions, { recursive: true });
  fs.mkdirSync(path.join(tmp, "private"));
  fs.writeFileSync(path.join(tmp, "private/windows.json"), '{"active":true}');
  for (const [key, description] of Object.entries({
    pulse: "户外活动单周复盘，汇总最近一周报名人数、访问和新增会员。",
    delta: "户外活动周环比，比较相邻两周的报名人数，分析变化与涨跌幅。",
    specs: "撰写产品需求文档，涵盖用户故事和异常场景的验收标准。",
    sound: "为活动宣传片录制配音。",
  })) {
    fs.mkdirSync(path.dirname(file(key)), { recursive: true });
    before[key] =
      "---\nname: " +
      key +
      "\ndescription: " +
      description +
      "\n---\n\n# 示例\n";
    fs.writeFileSync(file(key), before[key]);
  }
  const service = spawn(
    "python3",
    [
      "-B",
      "-c",
      "from skilltrail import windows; windows.notify = lambda: None; import run; run.main()",
      "--home",
      tmp,
      "--port",
      "0",
      "--no-browser",
    ],
    {
      env: { ...process.env, HOME: tmp, CODEX_HOME: codex },
      stdio: ["ignore", "pipe", "inherit"],
    },
  );
  let browser;
  try {
    const url = await new Promise((resolve, reject) => {
      service.stdout.once("data", (d) =>
        resolve(d.toString().trim().split(/\s+/)[1]),
      );
      service.once("exit", () => reject(new Error("test service unavailable")));
    });
    browser = await chromium.launch({
      headless: true,
      executablePath: process.env.CHROME,
    });
    const page = await browser.newPage({
      viewport: { width: 1360, height: 900 },
      reducedMotion: "reduce",
    });
    page.setDefaultTimeout(7000);
    const errors = [];
    let applied = 0;
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => {
      if (r.method() === "POST" && r.postDataJSON()?.apply) applied++;
      if (new URL(r.url()).origin !== new URL(url).origin)
        errors.push("unexpected external request");
    });
    const btn = (name) =>
      page.getByRole("button", { name, exact: true }).first();
    const click = async (name) => btn(name).click();
    const open = async (key) =>
      page.locator(".row").filter({ hasText: key }).first().click();
    const ready = () =>
      page.locator('#detail [data-act="approve"]:enabled').waitFor();
    await page.goto(url);
    await page.locator("#scope").filter({ hasText: "4 个 Skill" }).waitFor();
    const output = process.argv[2];
    if (output) {
      await page.getByText("暂无待审核的建议", { exact: true }).waitFor();
      await page.screenshot({ path: path.join(output, "empty.png") });
    }
    await click("接入设置");
    await page
      .getByText(/MiniLM/)
      .first()
      .waitFor();
    await click("取消");
    append("a", "请整理户外活动上周的报名人数和新增会员，只看上周表现。");
    append("b", "帮我对比户外活动本周和上周的报名人数，看看涨跌。");
    append("a", "上周共收到 120 份报名。", "assistant");
    append("b", "本周报名增加了约一成。", "assistant");
    // Verify each route separately so a swapped pair cannot pass by accident.
    append("a", feedback);
    await page.locator(".row").first().waitFor({ timeout: 120000 });
    assert.equal(
      await page.locator(".row .rowtop small").first().innerText(),
      "pulse",
    );
    append("b", feedback);
    await page.locator(".row").nth(1).waitFor({ timeout: 170000 });
    assert.equal(await page.locator(".row").count(), 2);
    for (const key of ["pulse", "delta"]) {
      await open(key);
      await ready();
      assert.match(await page.locator(".basis").innerText(), /本窗口近期任务/);
      assert.equal(
        await page.locator(".target code").innerText(),
        key + " / SKILL.md",
      );
      assert.equal(fs.readFileSync(file(key), "utf8"), before[key]);
    }
    console.log(
      "PASS two unnamed tasks, no invocation, same feedback, distinct targets",
    );
    assert.equal(applied, 0);
    await page.locator(".inline-review summary").click();
    assert.match(
      await page.locator(".inline-review .diff").innerText(),
      /标注统计口径/,
    );
    await page.locator(".inline-review summary").click();
    if (output) {
      await page.screenshot({ path: path.join(output, "review.png") });
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await open("delta");
    await ready();
    if (output)
      await page.screenshot({ path: path.join(output, "narrow.png") });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await click("确认写入");
    await btn("检查作品").waitFor();
    assert.equal(applied, 1);
    assert.match(fs.readFileSync(file("delta"), "utf8"), /标注统计口径/);
    assert.equal(fs.readFileSync(file("pulse"), "utf8"), before.pulse);
    await page.setViewportSize({ width: 1320, height: 890 });
    await click("版本历史");
    await click("撤回");
    await click("确认撤回");
    await page.getByText("已撤回", { exact: true }).first().waitFor();
    assert.equal(fs.readFileSync(file("delta"), "utf8"), before.delta);
    console.log("PASS one confirmation only, isolated write, exact rollback");
    await click("建议收件箱");
    await click("待审核");
    // A more ambiguous phrase previously made the reranker prefer the wrong sibling.
    // Either select the correct scope or leave it to the reviewer. Never write on arrival.
    const prior = applied;
    append("b", "以后报名图都要注明统计截止日。");
    const variant = page.locator(".row").filter({ hasText: "统计截止日" });
    await variant.waitFor({ timeout: 120000 });
    const choice = await variant.locator(".rowtop small").innerText();
    assert(
      ["delta", "未指定 Skill"].includes(choice),
      "Unexpected sibling selected: " + choice,
    );
    if (choice === "未指定 Skill") {
      await variant.click();
      await btn("选择目标 Skill").waitFor();
      assert.equal(await page.locator('[data-act="approve"]').count(), 0);
    }
    assert.equal(applied, prior);
    for (const other of Object.keys(before)) {
      assert.equal(fs.readFileSync(file(other), "utf8"), before[other]);
    }
    console.log(
      "PASS feedback variant, no unintended write. Selection:",
      choice,
    );
    await open("pulse");
    await ready();
    fs.appendFileSync(file("pulse"), "\nexternal edit\n");
    await click("确认写入");
    await btn("重新预览").waitFor();
    assert.equal(
      fs.readFileSync(file("pulse"), "utf8"),
      before.pulse + "\nexternal edit\n",
    );
    assert.deepEqual(errors, []);
    console.log("PASS stale preview blocked, external edit intact");
  } finally {
    if (browser) await browser.close();
    service.kill();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
