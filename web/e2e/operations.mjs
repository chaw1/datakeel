import assert from "node:assert/strict";
import { URLSearchParams } from "node:url";

export async function j5({ page, baseURL, profile }) {
  await page.goto(baseURL + "/#/workflows");
  const catalog = page.getByRole("region", { name: "Available workflows" });
  if (profile === "mobile") {
    await catalog.getByRole("button", { name: "Available workflows" }).click();
  }
  const cleanup = catalog.getByRole("button", { name: /low-quality-cleanup/ });
  await cleanup.getByText("1 approval gate", { exact: true }).waitFor();
  await cleanup.getByText(/^\d+ read-only$/).waitFor();
  await cleanup.click();
  await page
    .getByRole("heading", { name: "Low-quality sample cleanup" })
    .waitFor();

  const history = page.getByRole("region", { name: "Workflow history" });
  const readiness = history.getByRole("link", { name: "Release readiness" });
  const paused = history.getByRole("link", {
    name: "Low-quality sample cleanup",
  });
  await readiness.waitFor();
  await paused.waitFor();
  const filter = history.getByRole("button", { name: /Waiting for approval/ });
  await filter.click();
  assert.equal(await filter.getAttribute("aria-pressed"), "true");
  await readiness.waitFor({ state: "hidden" });
  await paused.click();

  const run = page.locator('[data-run-status="PAUSED"]');
  await run
    .getByRole("heading", { name: "Low-quality sample cleanup" })
    .waitFor();
  await run
    .locator('[data-step-id="delete"][data-step-status="PAUSED"]')
    .waitFor();
  const find = run.locator(
    '[data-step-id="find"][data-step-status="SUCCEEDED"]',
  );
  await find.locator("summary").click();
  const output = JSON.parse(await find.locator("pre").innerText());
  assert.deepEqual(
    output.data.objects.map((item) => item.properties.filename),
    ["empty.txt"],
  );
  const review = run.getByRole("link", { name: "Review approval" });
  const approvalHref = await review.getAttribute("href");
  const approvalId = new URLSearchParams(approvalHref.split("?")[1]).get(
    "plan",
  );
  assert.ok(approvalId, "workflow links to its pending plan");
  await review.click();
  const plan = page.getByRole("article", { name: /delete_files/ });
  await plan.waitFor();
  assert.equal(await plan.getAttribute("data-plan-id"), approvalId);
  await page.getByRole("link", { name: "Return to workflow" }).click();
  await run.getByRole("link", { name: "Review approval" }).waitFor();
}

export async function j6({ page, baseURL }) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (item) => item.url() === baseURL + "/api/harness/traces",
    ),
    page.goto(baseURL + "/#/traces"),
  ]);
  assert.equal(response.status(), 200);
  const traces = await response.json();
  assert.ok(Array.isArray(traces) && traces.length > 0);
  const metrics = page.getByRole("region", { name: "Model call metrics" });
  await metrics.getByText("P50", { exact: true }).waitFor();
  await metrics.getByText("P95", { exact: true }).waitFor();

  await page.getByRole("button", { name: "Jump to calls" }).click();
  await page.locator("#model-calls:focus").waitFor();
  const calls = page.getByRole("region", { name: "Model calls", exact: true });
  assert.equal(await calls.locator("article").count(), traces.length);
  const chain = calls.locator(".harness-chain").first();
  const call = chain.getByRole("article").first();
  const toggle = chain.locator(":scope > summary");
  if ((await chain.getAttribute("open")) === null) await toggle.click();
  await call.waitFor();
  await toggle.click();
  await call.waitFor({ state: "hidden" });
  await toggle.click();
  await call.waitFor();
  await call.locator("summary").click();
  await call.getByText("Provider", { exact: true }).waitFor();

  await page
    .getByRole("button", { name: "Explore execution and evaluations" })
    .click();
  await page.locator("#execution:focus").waitFor();
  await page
    .getByText("Governance, reliability and evaluations", { exact: true })
    .click();
  const overview = page.getByRole("region", { name: "Agent operations" });
  await overview
    .getByText(`All retained model calls: ${traces.length}`, { exact: true })
    .waitFor();
  await overview.getByText("Cache hit rate", { exact: true }).waitFor();
  const values = await overview.locator("dd").allTextContents();
  assert.equal(values.length, 6, "all six operations counters are present");
  for (const value of values) assert.match(value, /^\d+(?:\.\d+)?%?$/);

  const history = page.getByRole("region", {
    name: "Golden evaluation history",
  });
  await history.getByText("Passed: 1/1", { exact: true }).waitFor();
  assert.ok(
    await history
      .getByRole("combobox", { name: "Evaluation run" })
      .inputValue(),
  );
  await history.getByRole("heading", { name: "Regressed: 0" }).waitFor();
}

export async function j7({ page, baseURL, profile, datasetId }) {
  await page.goto(
    baseURL + "/#/agent?dataset=" + encodeURIComponent(datasetId),
  );
  await page.getByRole("heading", { level: 1, name: /Agent/ }).waitFor();
  await page.locator('[aria-controls="copilot-drawer"]').click();
  const drawer = page.getByRole("complementary", { name: "Workspace copilot" });
  const fullPage = drawer.getByRole("link", { name: "Full page" });
  const targetParams = async () =>
    new URLSearchParams((await fullPage.getAttribute("href")).split("?")[1]);
  assert.equal((await targetParams()).get("dataset"), datasetId);
  const attach = drawer.getByRole("button", { name: "Attach current view" });
  await attach.click();
  const paused = drawer.getByRole("button", { name: "Context paused" });
  assert.equal(await paused.getAttribute("aria-pressed"), "false");
  await paused.click();

  const prompt = "List the datasets.";
  await drawer.getByRole("combobox").selectOption("agent");
  await drawer.getByRole("textbox", { name: "Message" }).fill(prompt);
  await drawer.getByRole("button", { name: "Send message" }).click();
  await drawer
    .locator(".user-message")
    .getByText(prompt, { exact: true })
    .waitFor();
  const save = drawer.getByRole("button", { name: "Save as memory" });
  await save.click({ timeout: 45_000 });
  const dialog = page.getByRole("dialog", { name: "Save as memory" });
  const answer = await dialog.getByRole("textbox").inputValue();
  assert.equal(
    answer,
    "已列出当前数据集。",
    "the offline model returned its dataset inventory answer",
  );
  assert.equal(await dialog.getByRole("combobox").inputValue(), datasetId);
  const note = "Dataset inventory reviewed in the " + profile + " workspace.";
  await dialog.getByRole("textbox").fill(note);
  await dialog
    .getByRole("button", { name: "Save memory", exact: true })
    .click();
  await dialog
    .getByRole("status")
    .getByText("Saved for dataset " + datasetId + ".")
    .waitFor();
  await dialog.getByRole("button", { name: "Done" }).click();

  const conversationId = (await targetParams()).get("conversation");
  assert.ok(conversationId);
  await fullPage.click();
  const transcript = page.locator(".conversation-main").getByRole("region");
  await transcript.getByText(prompt, { exact: true }).waitFor();
  await transcript.getByText(answer, { exact: true }).waitFor();
  await page.goto(baseURL + "/#/memory");
  await page.locator("#memory-filter").selectOption(datasetId);
  const source = page.getByRole("link", {
    name: "Conversation " + conversationId,
    exact: true,
  });
  await page
    .getByRole("article")
    .filter({ has: source })
    .getByText(note, { exact: true })
    .waitFor();
}
