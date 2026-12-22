// Run with a fresh, disposable demo database, never your normal workspace.
const { chromium } = require("playwright");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { spawn } = require("node:child_process");
const assert = require("node:assert/strict");
(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "trail-e2e-"));
  const service = spawn(
    "python3",
    ["run.py", "--home", tmp, "--port", "0", "--no-browser"],
    {
      stdio: ["ignore", "pipe", "inherit"],
      env: {
        ...process.env,
        HOME: tmp,
        CODEX_HOME: path.join(tmp, "fake-codex"),
      },
    },
  );
  process.on("exit", () => service.kill());
  const origin = await new Promise((resolve, reject) => {
    service.once("error", reject);
    service.once("exit", () => reject(Error("Test server failed")));
    service.stdout.once("data", (d) =>
      resolve(d.toString().trim().split(/\s+/)[1]),
    );
  });
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROME,
  });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(4000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    await page.goto(origin);
    await page.locator(".subject").waitFor();
    assert(await page.getByText("演示空间", { exact: true }).count());
    for (const width of [1440, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      await page.screenshot({
        path: (process.env.TMPDIR || "/tmp") + "/skilltrail-" + width + ".png",
        fullPage: true,
      });
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    const click = (name) =>
      page.getByRole("button", { name, exact: true }).click();
    await page.setViewportSize({ width: 1440, height: 1100 });
    await click("运行示例");
    await page.getByText("需复核", { exact: true }).first().waitFor();
    await page.screenshot({
      path: path.join(os.tmpdir(), "trail-samples.png"),
    });
    await click("完成");
    await page.setViewportSize({ width: 1440, height: 900 });
    await click("预览并采纳");
    await click("确认写入");
    await click("检查作品");
    await click("填入示例");
    await click("开始检查");
    await page.locator("dialog .review").waitFor();
    await click("完成");
    await click("技能库");
    await page.getByText("模拟上游更新").first().click();
    await page.getByRole("button", { name: "确认合并" }).waitFor();
    await page.screenshot({
      path: path.join(os.tmpdir(), "trail-upstream.png"),
    });
    await click("确认合并");
    await click("版本历史");
    await page.getByText("撤回", { exact: true }).first().click();
    await click("确认撤回");
    await page.getByText("已撤回", { exact: true }).waitFor();
    await page.getByText("撤回", { exact: true }).first().click();
    await click("确认撤回");
    await page.locator(".logline .badge").nth(1).waitFor();
    await page.locator("nav button").first().click();
    await click("待审核");
    await click("编辑");
    await page.locator("#kind").selectOption("custom");
    await page.fill("#pattern", "路线");
    await click("预览修改");
    await click("继续编辑");
    assert.equal(await page.locator("#pattern").inputValue(), "路线");
    await click("取消");
    await click("忽略");
    await click("已忽略");
    await click("恢复到待审核");
    await click("演示空间");
    await click("本机空间");
    await page.getByText("这里暂时没有建议").waitFor();
    const cross = await page.request.post(origin + "/api", {
      data: { cmd: "state", workspace: "local" },
    });
    assert.equal(cross.status(), 403);
    assert.equal((await page.request.get(origin + "/run.py")).status(), 404);
    assert.deepEqual(errors, []);
    console.log(
      "PASS: 4 viewport widths and complete approval / artifact / upstream / revert / edit / isolation workflow",
    );
  } finally {
    await browser.close();
    service.kill();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
