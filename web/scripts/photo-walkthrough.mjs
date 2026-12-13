// Run on a disposable local demo. Prepares one approval and never executes it.
// node scripts/photo-walkthrough.mjs http://127.0.0.1:8773 ../artifacts/walkthrough
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir } from "node:fs/promises";
import path from "node:path";

import { chromium } from "playwright";

import {
  appearance,
  localApi,
  localBase,
  prepareFixture,
  preparePage,
  settle,
  viewport,
} from "./screenshots-helpers.mjs";

const base = localBase(process.argv[2] ?? "http://127.0.0.1:8773");
const output = path.resolve(process.argv[3] ?? "../artifacts/walkthrough");
const browser = await chromium.launch({
  ...(process.platform === "darwin" ? { channel: "chrome" } : {}),
});

async function record(locale) {
  const zh = locale === "zh";
  const frameDir = path.join(output, locale);
  await mkdir(frameDir, { recursive: true });
  const context = await browser.newContext({
    viewport,
    reducedMotion: "reduce",
    timezoneId: "Asia/Shanghai",
    serviceWorkers: "block",
  });
  const issues = [];
  await context.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (
      url.origin !== base.origin ||
      (request.method() !== "GET" &&
        !["/api/evidence/query", "/api/ask"].includes(url.pathname))
    ) {
      issues.push(request.method() + " " + url.pathname);
      await route.abort();
      return;
    }
    await route.continue();
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => issues.push(error.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") issues.push(msg.text());
  });
  page.on("response", (response) => {
    if (response.status() >= 400) issues.push(response.url());
  });
  const api = localApi(context, base, []);
  const fixture = await prepareFixture(api);
  assert.equal(fixture.fileCount, 22);
  assert.equal(fixture.planAction, "delete_files");
  const frame = async (number) => {
    await settle(page);
    await page.screenshot({
      path: path.join(frameDir, number + ".png"),
      animations: "disabled",
    });
  };
  const button = (name) => page.getByRole("button", { name, exact: true });
  const inspect = async (name) => {
    await button(
      (zh ? "查看 " : "Inspect ") + "val/" + name + "/image.jpg",
    ).click();
    await page.locator(".evidence-inspector img").waitFor();
  };
  const matchCount = async (count) => {
    await page
      .getByText(zh ? count + " 个匹配样本" : count + " matching samples", {
        exact: true,
      })
      .waitFor();
  };
  await page.goto(base.origin + "/#/evidence");
  await appearance(page, locale, "light");
  await preparePage(page, { name: "evidence" }, fixture);
  await matchCount(22);
  const filters = page.locator(".evidence-filter-panel > summary");
  await filters.click();
  await page
    .getByRole("combobox", {
      name: zh ? "样本划分" : "Sample split",
      exact: true,
    })
    .selectOption("val");
  await matchCount(8);
  await filters.click();
  await inspect("quebec-autumn");
  await frame(1);
  await page.keyboard.press("Escape");
  await button(
    zh ? "查找行人标注缺口" : "Find pedestrian annotation gaps",
  ).click();
  await matchCount(5);
  await frame(2);
  await inspect("quebec-winter");
  await button(zh ? "原图" : "Original").click();
  await frame(3);
  const boxes = page.locator(".evidence-inspector .annotation-box");
  assert.equal(await boxes.count(), 0);
  await button(zh ? "标注图" : "Annotations").click();
  await frame(4);
  assert.equal(await boxes.count(), 3);
  for (const box of await boxes.all()) {
    const label = await box.locator("span").boundingBox();
    const target = await box.boundingBox();
    assert.ok(
      label && target && label.y + label.height <= target.y + 2,
      "Labels must leave the cars visible",
    );
  }
  await page.keyboard.press("Escape");
  await page.goto(base.origin + "/#/ask");
  await preparePage(page, { name: "ask" }, fixture);
  await frame(5);
  await page.goto(base.origin + "/#/approvals");
  await preparePage(page, { name: "approval" }, fixture);
  await frame(6);
  assert.deepEqual(issues, []);
  await context.close();
  execFileSync("ffmpeg", [
    "-v",
    "error",
    "-y",
    "-framerate",
    "1/3",
    "-start_number",
    "1",
    "-i",
    path.join(frameDir, "%d.png"),
    "-filter_complex",
    "scale=1200:-1:flags=lanczos,split[view][pal];[pal]palettegen=stats_mode=single[palette];[view][palette]paletteuse=new=1:dither=bayer:bayer_scale=4",
    "-frames:v",
    "6",
    "-loop",
    "0",
    "-final_delay",
    "300",
    path.join(output, zh ? "demo-walkthrough-zh.gif" : "demo-walkthrough.gif"),
  ]);
}

try {
  await record("en");
  await record("zh");
} finally {
  await browser.close();
}
