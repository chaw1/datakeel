// Copyright 2026 Datakeel contributors
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict";
import { join } from "node:path";
import { URLSearchParams } from "node:url";

const workbenchHeading = /^Workbench · \d+ need attention$/;
const mainNav = (page) =>
  page.getByRole("navigation", { name: "Main navigation" });
const advancedLink = (page) =>
  mainNav(page).getByRole("link", { name: "Annotation workbench" });

async function openWorkbench(page, baseURL) {
  await page.goto(baseURL);
  await page
    .getByRole("heading", { name: workbenchHeading, level: 1 })
    .waitFor();
  // A nonzero dataset KPI distinguishes the seeded snapshot from the initial zero placeholders.
  await page.getByRole("link", { name: /^Datasets: [1-9]\d*$/ }).waitFor();
}

async function showNavigation(page, profile, name = "Main navigation") {
  if (profile === "mobile") {
    await page.getByRole("button", { name, exact: true }).click();
    await page.getByRole("dialog", { name, exact: true }).waitFor();
  }
  await page.getByRole("navigation", { name, exact: true }).waitFor();
}

async function verifyQueues(page, baseURL) {
  async function snapshot(path) {
    const response = await page.waitForResponse(
      (item) => item.url() === baseURL + path,
    );
    assert.equal(response.status(), 200, path);
    return response.json();
  }
  const [approvals, tasks, datasets] = await Promise.all([
    snapshot("/api/approvals"),
    snapshot("/api/tasks"),
    snapshot("/api/datasets?include=quality"),
    openWorkbench(page, baseURL),
  ]);
  const running = tasks.filter(({ state }) =>
    ["RUNNING", "PENDING", "QUEUED"].includes(state),
  ).length;
  const alerts = datasets.filter(
    ({ quality_score: score }) => score != null && score < 60,
  ).length;
  const total = approvals.length + running + alerts;
  assert.ok(total > 0, "Expected pending work in the seeded workspace");
  const library = page.getByRole("link", {
    name: `Datasets: ${datasets.length}`,
    exact: true,
  });
  assert.equal(await library.getAttribute("href"), "#/datasets");
  await page
    .getByRole("heading", {
      level: 1,
      name: `Workbench · ${total} need attention`,
      exact: true,
    })
    .waitFor();
  const queues = page.getByRole("region", { name: "Review queues" });
  assert.equal(await queues.count(), 1);
  for (const [key, label, count, title, href] of [
    [
      "approvals",
      "Awaiting approval",
      approvals.length,
      `Pending approval · ${approvals.length}`,
      "#/approvals?status=pending",
    ],
    [
      "runs",
      "Active pipelines",
      running,
      `Running pipelines · ${running}`,
      "#/runs?type=pipeline&state=active",
    ],
    [
      "quality",
      "Quality alerts",
      alerts,
      `Quality alerts · ${alerts} ${alerts === 1 ? "dataset" : "datasets"}`,
      "#/quality?filter=alerts",
    ],
  ]) {
    const kpi = page.getByRole("link", {
      name: `${label}: ${count}`,
      exact: true,
    });
    assert.equal(await kpi.getAttribute("href"), href);
    const section = queues.locator(`[data-workbench="${key}"]`);
    if (count === 0) {
      assert.equal(
        await section.count(),
        0,
        `Empty ${label} queue should be omitted`,
      );
      continue;
    }
    await section.getByRole("heading", { name: title, exact: true }).waitFor();
    assert.equal(
      await section.locator(".workbench-queue-link").getAttribute("href"),
      href,
    );
  }
}

export async function j1({ page, baseURL, profile }) {
  await verifyQueues(page, baseURL);
  await showNavigation(page, profile);
  assert.equal(await mainNav(page).locator("[data-nav-group]").count(), 3);
  for (const [group, label] of [
    ["dataGroup", "Workbench"],
    ["knowledgeGroup", "Knowledge graph"],
    ["agentsGroup", "Workflows"],
  ]) {
    await mainNav(page)
      .locator(`[data-nav-group="${group}"]`)
      .getByRole("link", { name: label, exact: true })
      .waitFor();
  }
  const focused = page.getByRole("button", {
    name: "Focused view",
    expanded: false,
  });
  const all = page.getByRole("button", { name: "All modules", expanded: true });
  await focused.waitFor();
  assert.equal(
    await advancedLink(page).count(),
    0,
    "Focused navigation hides advanced modules",
  );
  await focused.click();
  await advancedLink(page).waitFor();
  await page.reload();
  await showNavigation(page, profile);
  await all.waitFor();
  await advancedLink(page).waitFor();
  await all.click();
  await page.reload();
  await showNavigation(page, profile);
  await focused.waitFor();
  assert.equal(
    await advancedLink(page).count(),
    0,
    "Focused navigation survives refresh",
  );

  if (profile === "mobile") {
    await page.getByRole("button", { name: "Close navigation" }).click();
    await mainNav(page).waitFor({ state: "hidden" });
  }
  await page.keyboard.press("Meta+k");
  const palette = page.getByRole("dialog");
  await palette.getByRole("combobox").fill("Knowledge graph");
  await palette.getByRole("link", { name: /Knowledge graph/ }).click();
  await page.waitForURL((url) => url.hash === "#/kg");
  await page
    .getByRole("heading", { name: "Knowledge graph", level: 1 })
    .waitFor();
  await palette.waitFor({ state: "hidden" });
}

export async function j8({ page, baseURL, profile }) {
  await page.goto(`${baseURL}/#/ask`);
  await page.getByRole("heading", { name: /^Ask data ·/ }).waitFor();
  const question = page.getByRole("textbox", { name: "Business question" });
  await page.getByRole("button", { name: "Shipment revenue · owner" }).click();
  assert.equal(await question.inputValue(), "Who owns shipment_amount?");
  assert.ok(
    await page
      .getByRole("button", { name: "Ask data", exact: true })
      .isEnabled(),
  );
  await showNavigation(page, profile);
  await mainNav(page).getByRole("link", { name: "Knowledge graph" }).click();
  await page
    .getByRole("heading", { name: "Knowledge graph", level: 1 })
    .waitFor();
  const graphTab = page.getByRole("tab", { name: "Graph", exact: true });
  await graphTab.waitFor();
  await page.getByRole("combobox", { name: "Graph dataset" }).selectOption({
    label: "Business notes · knowledge graph demo",
  });
  const [graphResponse] = await Promise.all([
    page.waitForResponse(
      (response) => new URL(response.url()).pathname === "/api/kg/graph",
    ),
    graphTab.click(),
  ]);
  assert.equal(graphResponse.status(), 200);
  const { nodes, edges } = await graphResponse.json();
  assert.ok(nodes.length > 0 && edges.length > 0, "Expected a seeded graph");
  const graph = page.getByRole("group", {
    name: "Knowledge graph with review and verification states",
  });
  await graph.locator(".kg-graph-node").first().waitFor();
  assert.equal(await graph.locator(".kg-graph-node").count(), nodes.length);
  assert.equal(await graph.locator(".kg-edge").count(), edges.length);
}

async function openStaticAlias(page, baseURL, path) {
  const response = await page.goto(`${baseURL}${path}`);
  assert.equal(response?.status(), 200, `Expected an HTML document at ${path}`);
  assert.match(response.headers()["content-type"], /text\/html/);
}

async function openWorkbenchWithReviewFixture(page, baseURL) {
  const [response] = await Promise.all([
    page.waitForResponse((item) => item.url() === baseURL + "/api/datasets"),
    openWorkbench(page, baseURL),
  ]);
  assert.equal(response.status(), 200);
  const datasets = await response.json();
  const fixture = datasets.find(
    (dataset) => dataset.name === "E2E delivery review",
  );
  assert.ok(fixture, "The workbench must expose the delivery review fixture");
  return fixture.id;
}

export async function j9({ page, baseURL, profile }) {
  const labelingChunk = (url) =>
    /\/assets\/LabelingPage-[\w-]+\.js$/.test(new URL(url).pathname);
  const requested = [];
  const observe = (request) => {
    if (labelingChunk(request.url())) requested.push(request.url());
  };
  page.on("request", observe);
  let datasetId;
  try {
    datasetId = await openWorkbenchWithReviewFixture(page, baseURL);
    await showNavigation(page, profile);
    await page.getByRole("button", { name: "Focused view" }).click();
    await page.waitForLoadState("networkidle");
    assert.deepEqual(
      requested,
      [],
      "Workbench downloaded the labeling chunk before navigation",
    );
    const [chunk] = await Promise.all([
      page.waitForResponse((response) => labelingChunk(response.url())),
      advancedLink(page).click(),
    ]);
    assert.equal(chunk.status(), 200);
    await page.waitForURL((url) => url.hash === "#/labeling");
    await page
      .getByRole("heading", {
        name: /^(Annotation workbench|No production projects yet\.)/,
      })
      .waitFor();
    assert.deepEqual(
      requested,
      [chunk.url()],
      "Labeling should request its chunk once",
    );
  } finally {
    page.off("request", observe);
  }

  for (const [path, type] of [
    ["/tasks", "pipeline"],
    ["/action-runs", "action"],
  ]) {
    await openStaticAlias(page, baseURL, path);
    await page.waitForURL((url) => url.hash === `#/runs?type=${type}`);
    assert.equal(
      await page.getByRole("combobox", { name: "Run type" }).inputValue(),
      type,
    );
  }
  for (const [path, tab, label] of [
    ["/lineage", "relations", "Relations"],
    ["/report", "report", "Report"],
  ]) {
    const id = encodeURIComponent(datasetId);
    await openStaticAlias(page, baseURL, `${path}?dataset=${id}`);
    await page.waitForURL((url) => {
      const [route, query] = url.hash.split("?");
      return (
        route === `#/object/dataset/${id}` &&
        new URLSearchParams(query).get("tab") === tab
      );
    });
    const selected = page
      .getByRole("article")
      .getByRole("link", { name: label, exact: true });
    await selected.waitFor({ timeout: 60_000 });
    assert.equal(await selected.getAttribute("aria-current"), "page");
    if (tab === "relations")
      await page
        .getByRole("region", { name: "Relations", exact: true })
        .waitFor();
    else await page.getByText("IN THIS REPORT", { exact: true }).waitFor();
  }
}

export async function j10({ page, baseURL, artifacts, profile }) {
  await openWorkbench(page, baseURL);
  const paperColor = () =>
    page
      .locator("html")
      .evaluate(
        (root) =>
          root.ownerDocument.defaultView.getComputedStyle(root).backgroundColor,
      );
  await page
    .getByRole("combobox", { name: "Theme", exact: true })
    .selectOption("light");
  await page.locator('html[lang="en"][data-theme="light"]').waitFor();
  const light = await paperColor();
  await page.getByRole("combobox", { name: "Language" }).selectOption("zh");
  await page.getByRole("combobox", { name: "主题" }).selectOption("dark");
  await page.locator('html[lang="zh"][data-theme="dark"]').waitFor();
  await page
    .getByRole("heading", { name: /^工作台 · \d+ 项待处理$/ })
    .waitFor();
  assert.notEqual(
    await paperColor(),
    light,
    "Dark theme must change the rendered background",
  );
  await page.reload();
  await page.locator('html[lang="zh"][data-theme="dark"]').waitFor();
  await page
    .getByRole("heading", { name: /^工作台 · \d+ 项待处理$/ })
    .waitFor();
  await page.getByRole("link", { name: /^数据集: [1-9]\d*$/ }).waitFor();
  const darkScreenshot = join(artifacts, `${profile}-J10-zh-dark.png`);
  await page.screenshot({ path: darkScreenshot, animations: "disabled" });
  const navigation = page.getByRole("navigation", { name: "主导航" });
  const destinations = [
    ["数据库", /^数据库 ·/],
    ["数据目录", /^数据目录 ·/],
    ["资产市场", /^资产市场 ·/],
    ["自定义算子", "自定义算子"],
    ["质量规则", "质量规则"],
    ["数据标准", "数据标准"],
    ["本体浏览", /^本体浏览 ·/],
    ["审批待办", /^审批待办 ·/],
  ];
  for (const [index, [name, heading]] of destinations.entries()) {
    await showNavigation(page, profile, "主导航");
    if (index === 0)
      await page.getByRole("button", { name: "聚焦视图" }).click();
    await navigation.getByRole("link", { name, exact: true }).click();
    if (profile === "mobile") await navigation.waitFor({ state: "hidden" });
    await page.getByRole("heading", { level: 1, name: heading }).waitFor();
    await page.waitForLoadState("networkidle");
    assert.deepEqual(
      await page.getByRole("main").getByRole("alert").allTextContents(),
      [],
      name,
    );
  }

  await page.getByRole("combobox", { name: "主题" }).selectOption("light");
  await page.getByRole("combobox", { name: "语言" }).selectOption("en");
  await page.reload();
  await page.locator('html[lang="en"][data-theme="light"]').waitFor();
  await page.getByRole("heading", { level: 1, name: /^Approvals ·/ }).waitFor();
  assert.equal(await paperColor(), light);
  return darkScreenshot;
}
