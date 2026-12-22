// Browser acceptance on disposable demo data. Every local response is synthetic.
const { chromium } = require("playwright"),
  fs = require("node:fs"),
  path = require("node:path"),
  os = require("node:os"),
  assert = require("node:assert/strict"),
  { spawn } = require("node:child_process");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "trail-accept-")),
  out = process.argv[2] || tmp;
const server = spawn(
  "python3",
  ["-B", "run.py", "--home", tmp, "--port", "0", "--no-browser"],
  {
    stdio: ["ignore", "pipe", "inherit"],
    env: { ...process.env, HOME: tmp, CODEX_HOME: tmp + "/test-codex" },
  },
);
(async () => {
  const url = await new Promise((res, rej) => {
    server.stdout.once("data", (d) => res(d.toString().trim().split(/\s+/)[1]));
    server.once("exit", () => rej(Error("server failed")));
  });
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME,
  });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
    reducedMotion: "reduce",
  });
  page.setDefaultTimeout(4000);
  const q = (s) => page.locator(s),
    btn = (name) => page.getByRole("button", { name, exact: true }).first(),
    click = (n) => btn(n).click(),
    wait = (ms) => page.waitForTimeout(ms),
    has = async (s) => page.getByText(s, { exact: false }).first().waitFor(),
    shot = async (n) => {
      await wait(80);
      await page.screenshot({ path: path.join(out, n + ".png") });
    };
  const adjust = async (width, height) => {
    await page.setViewportSize({ width, height });
    await wait(90);
  };
  const bounds = async () =>
    assert(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll("dialog[open] footer button")].every(
            (b) => {
              const r = b.getBoundingClientRect();
              return (
                r.bottom <= innerHeight &&
                r.left >= 0 &&
                r.right <= innerWidth &&
                r.height >= 35
              );
            },
          ),
      ),
    );
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  let saved = 0,
    stale = false,
    fail = false,
    offline = false,
    local,
    load,
    applied = false,
    modelCalls = 0;
  await page.route("**/api", async (route) => {
    const body = route.request().postDataJSON(),
      reply = (v, status = 200) =>
        route.fulfill({ json: v, status }).catch(() => {});
    if (body.workspace === "local") {
      if (body.cmd === "state") return reply(local);
      if (body.cmd === "thread") {
        local.live.active = body.active;
        local.live.status = body.active ? "已连接" : "已暂停";
        return reply(local.live);
      }
      if (body.cmd === "change")
        return reply({ error: "模拟读取失败，检查链接" }, 400);
      if (body.cmd === "model") {
        modelCalls++;
        await wait(900);
        return reply({
          rule: "迟到的意见",
          reusable: true,
          reason: "review",
          target: "field-notes",
        });
      }
      throw Error("Unexpected local API " + body.cmd);
    }
    if (body.cmd === "state" && offline) {
      offline = false;
      return reply({ error: "模拟服务不可用" }, 400);
    }
    if (body.cmd === "change" && body.apply) {
      saved++;
      if (stale) {
        stale = false;
        return reply({ error: "预览已变化，请重新核对" }, 400);
      }
      if (fail) {
        fail = false;
        offline = true;
      }
      await wait(90);
    }
    if (body.cmd === "state") {
      const r = await route.fetch();
      load = await r.json();
      return route.fulfill({ response: r });
    }
    return route.continue();
  });
  try {
    await page.goto(url);
    await q(".subject").waitFor();
    local = structuredClone(load);
    local.demo = false;
    local.offline = true;
    local.qwen = true;
    local.retrieval = true;
    local.live = {
      scope: "all",
      active: true,
      status: "已连接",
      engine: "离线测试模型",
      names: local.skills.map((s) => s.name),
      reviewed: 3,
      latest: 0,
      single: true,
    };
    const original = fs.readFileSync(
      path.join(tmp, "demo/sandbox/field-notes/SKILL.md"),
      "utf8",
    );
    const viewports = [
      [1440, 900],
      [1024, 768],
      [768, 1024],
      [390, 844],
      [320, 568],
      [844, 390],
    ];
    for (const [w, h] of viewports) {
      await adjust(w, h);
      await bounds();
      await shot("screen-" + w);
      await q(".row").nth(3).click();
      await click("编辑");
      await q("#kind").selectOption("custom");
      await q("#pattern").fill("条件");
      await bounds();
      await q("dialog .content").evaluate(
        (el) => (el.scrollTop = el.scrollHeight),
      );
      await shot("editor-" + w);
      assert(
        await q("#pattern").evaluate(
          (el) =>
            el.getBoundingClientRect().bottom <=
            document.querySelector("dialog footer").getBoundingClientRect()
              .top +
              1,
        ),
      );
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      await page.keyboard.press("Escape");
      await click("放弃修改");
      if (w < 800) {
        await page.goBack();
        await q(".row").first().waitFor();
        assert.equal(
          await q(".row[aria-current=true]").getAttribute("data-id"),
          "4",
        );
      }
    }
    console.log("PASS six viewports, fixed footer, keyboard, mobile history");
    await adjust(1440, 900);
    await q(".row").first().click();
    await click("运行示例");
    await click("完成");
    await click("刷新");
    await wait(180);
    assert.equal(load.checks.length, 0);
    await click("预览并采纳");
    await btn("确认写入").waitFor();
    assert.equal(saved, 0);
    stale = true;
    await click("确认写入");
    await has("预览已变化");
    await click("重新预览");
    await btn("确认写入").waitFor();
    fail = true;
    await btn("确认写入").evaluate((b) => {
      b.click();
      b.click();
    });
    await has("已保存，列表刷新失败");
    await click("重试读取");
    await btn("检查作品").waitFor();
    assert.equal(saved, 2);
    assert.equal(load.history.length, 1);
    await click("检查作品");
    await click("填入示例");
    await click("开始检查");
    await q("dialog .review").waitFor();
    await click("完成");
    assert((await q("#artifact").inputValue()).includes("市场分析"));
    await q("#artifact").fill("# 长线路报名减少主要集中在雨天");
    await has("内容已修改");
    await click("开始检查");
    await q("dialog .pass").waitFor();
    await click("完成");
    assert.equal(load.checks.length, 2);
    await click("填入示例");
    await click("取消");
    await click("选择文件");
    await q("#file").setInputFiles({
      name: "example.md",
      mimeType: "text/plain",
      buffer: Buffer.from("# 市场分析"),
    });
    await click("开始检查");
    await q("dialog .review").waitFor();
    await click("完成");
    await click("刷新");
    await wait(150);
    assert.equal(
      await q("#file").evaluate((el) => el.files[0].name),
      "example.md",
    );
    await click("粘贴内容");
    await click("开始检查");
    await q("dialog .pass").waitFor();
    await click("完成");
    assert.equal(load.checks.length, 4);
    await click("选择文件");
    await click("移除文件");
    assert.equal(await q("#file").evaluate((el) => el.files.length), 0);
    console.log(
      "PASS double confirm, stale token, saved + failed read, 4 checks, text and file isolation",
    );
    await click("技能库");
    await click("模拟上游更新");
    await click("确认合并");
    await click("版本历史");
    await page
      .getByRole("button", { name: "撤回", exact: true })
      .last()
      .click();
    await has("目标后来有修改");
    await shot("blocked");
    await click("取消");
    for (let i = 0; i < 2; i++) {
      await click("撤回");
      await click("确认撤回");
      await q(".logline .badge").nth(i).waitFor();
    }
    assert.equal(
      fs.readFileSync(
        path.join(tmp, "demo/sandbox/field-notes/SKILL.md"),
        "utf8",
      ),
      original,
    );
    await click("查看待审核");
    await click("添加反馈");
    await q("#feedback").fill("每份路线说明均应标明集合时间");
    await click("加入待审核");
    await click("选择目标 Skill");
    assert.equal(
      await page.evaluate(() => document.activeElement.id),
      "target",
    );
    assert.equal(await q("#target").inputValue(), "");
    await q("#target").selectOption("field-notes");
    await q("#kind").selectOption("custom");
    await q("#forbidden").selectOption("1");
    await click("预览修改");
    await q("#pattern[aria-invalid=true]").waitFor();
    await q("#pattern").fill("迟到");
    await click("预览修改");
    await click("继续编辑");
    assert.equal(await q("#forbidden").inputValue(), "1");
    assert.equal(await q("#pattern").inputValue(), "迟到");
    await page.keyboard.press("Escape");
    await click("继续编辑");
    await click("取消");
    await click("放弃修改");
    await click("添加反馈");
    await q("#feedback").fill("每份路线说明均应标明集合时间");
    await click("加入待审核");
    await has("相同建议已合并");
    assert.equal(load.proposals.length, 5);
    console.log(
      "PASS blocked older version, exact restoration, missing target, validation, dirty drafts, deduplication",
    );
    await click("演示空间");
    await click("本机空间");
    await q(".row").nth(2).click();
    await click("已忽略");
    await click("待审核");
    assert.equal(
      await q(".row[aria-current=true]").getAttribute("data-id"),
      "3",
    );
    await q(".row").nth(2).focus();
    const before = await page.evaluate(() => history.length);
    local.live.latest = 50;
    local.proposals.unshift({
      ...local.proposals[0],
      id: 50,
      rule: "每次都列明讨论日期",
      title: "工作偏好",
      kind: "review",
    });
    await btn("有新建议 · 查看").waitFor();
    assert.equal(
      await q(".row[aria-current=true]").getAttribute("data-id"),
      "3",
    );
    assert.equal(
      await page.evaluate(() => document.activeElement.dataset.id),
      "3",
    );
    assert.equal(await page.evaluate(() => history.length), before);
    await shot("arrival");
    await click("有新建议 · 查看");
    await has("每次都列明讨论日期");
    await click("本地模型复核");
    await click("获取复核建议");
    await wait(120);
    await click("取消");
    await q(".row").nth(1).click();
    await click("编辑");
    await wait(1100);
    assert.equal(modelCalls, 1);
    assert.equal(await q("#dialog-title").textContent(), "编辑规则");
    await click("取消");
    await click("接入设置");
    await shot("scope");
    await click("暂停监听");
    await has("已暂停");
    await click("设置");
    await click("恢复监听");
    await has("已连接");
    await click("技能库");
    await click("检查上游更新");
    await q("#url").fill("https://example.org/test");
    await click("获取并对比");
    await has("模拟读取失败");
    assert.equal(await q("#url").inputValue(), "https://example.org/test");
    await click("取消");
    local.proposals[1].status = "ignored";
    await adjust(390, 844);
    await page.goto(url + "/?workspace=local&review=1");
    await btn("恢复到待审核").waitFor();
    await page.goto(url + "/?workspace=local&review=9999");
    await has("这条建议已失效");
    assert.equal(await q(".subject").count(), 0);
    assert.deepEqual(await page.evaluate(() => Object.keys(localStorage)), [
      "trail-space",
    ]);
    assert.deepEqual(errors, []);
    console.log(
      "PASS live polling, selection + focus, model cancellation, mock connection, retained URL, deep links, no persisted drafts",
    );
  } catch (e) {
    await shot("failure");
    console.error(errors);
    throw e;
  } finally {
    await browser.close();
  }
})()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(() => server.kill());
