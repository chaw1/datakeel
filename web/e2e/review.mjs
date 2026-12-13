// Copyright 2026 Datakeel contributors
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict";

export { j4 } from "./review-delivery.mjs";

const button = (view, name) => view.getByRole("button", { name, exact: true });

async function applySplit(page, action, datasetId) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (response) => {
        if (!response.url().endsWith("/api/evidence/query")) return false;
        const query = response.request().postDataJSON();
        return query.dataset_id === datasetId && query.split === "val";
      },
      { timeout: 90000 },
    ),
    action(),
  ]);
  assert.equal(response.status(), 200);
  const { items, total } = await response.json();
  assert.ok(total > 0 && items.length > 0);
  assert.ok(items.every((item) => item.split === "val"));
  await page
    .locator(".evidence-results-heading")
    .getByText(`${total} matching samples`)
    .waitFor();
  return total;
}

async function rejectMismatchedSlice(page, panel, recipe) {
  const requests = [];
  const observe = (request) => {
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method())) {
      requests.push([request.method(), new URL(request.url()).pathname]);
    }
  };
  const readLibrary = () =>
    page.evaluate(
      (id) => globalThis.localStorage.getItem("datakeel.evidence.slices:" + id),
      recipe.datasetId,
    );
  const originalLibrary = await readLibrary();
  assert.ok(originalLibrary);
  page.context().on("request", observe);
  try {
    await button(panel, "Import JSON").click();
    const field = panel.getByRole("textbox", { name: "Slice JSON" });
    const importSlice = button(panel, "Import slice");
    const alert = panel.getByRole("alert", { name: "Saved slice error" });
    // The exported v1 format uses datasetId; the evidence query API uses dataset_id.
    const { datasetId, ...rest } = recipe;
    await field.fill(
      JSON.stringify({ ...rest, dataset_id: datasetId + "-other" }),
    );
    await importSlice.click();
    await alert.filter({ hasText: /all required fields/ }).waitFor();
    await field.fill(
      JSON.stringify({ ...recipe, datasetId: datasetId + "-other" }),
    );
    await importSlice.click();
    await alert.filter({ hasText: /belongs to another dataset/ }).waitFor();
    assert.equal(await readLibrary(), originalLibrary);
    assert.deepEqual(
      requests,
      [],
      "Rejected imports must never issue a backend write request",
    );
  } finally {
    page.context().off("request", observe);
  }
}

async function openEvidenceFilters(filters, profile) {
  if (profile === "mobile") {
    const tools = button(filters, "Filters and sorting");
    await tools.click();
    assert.equal(await tools.getAttribute("aria-expanded"), "true");
  }
  await filters.getByText("Evidence filters", { exact: true }).click();
}

export async function j2({ page, baseURL, profile }) {
  await page.goto(baseURL + "/#/evidence");
  const dataset = page.getByRole("combobox", { name: "Evidence dataset" });
  const [datasetId] = await dataset.selectOption({
    label: "Street crossings · evidence demo",
  });
  const initialResults = page
    .locator(".evidence-results-heading")
    .getByText(/matching samples/);
  await initialResults.waitFor({ timeout: 90000 });
  const filters = page.getByRole("region", { name: "Evidence filters" });
  await openEvidenceFilters(filters, profile);
  const split = filters.getByRole("combobox", { name: "Sample split" });
  const total = await applySplit(
    page,
    () => split.selectOption("val"),
    datasetId,
  );
  await page
    .getByRole("button", { name: /^Inspect val\/quebec-winter\/image\.jpg$/ })
    .first()
    .click();
  const detail = page.getByRole("dialog", { name: "Sample evidence details" });
  await detail.locator(".evidence-inspector").waitFor();
  await button(detail, "Close sample details").click();

  const panel = filters.getByRole("region", { name: "Saved slices" });
  const name = "Review validation partition";
  await button(panel, "Saved slices").click();
  await button(panel, "Save current query").click();
  await panel.getByRole("textbox", { name: "Slice name" }).fill(name);
  await button(panel, "Save slice").click();
  await panel.getByText("Slice saved.", { exact: true }).waitFor();

  await page.reload();
  await dataset.selectOption({ label: "Street crossings · evidence demo" });
  await initialResults.waitFor({ timeout: 90000 });
  await openEvidenceFilters(filters, profile);
  assert.equal(
    await split.inputValue(),
    "",
    "A reload should start with the live unfiltered query",
  );
  await button(panel, "Saved slices").click();
  await panel
    .getByRole("combobox", { name: "Saved slice" })
    .selectOption({ label: name });
  assert.equal(
    await applySplit(
      page,
      () => button(panel, "Load slice").click(),
      datasetId,
    ),
    total,
  );
  assert.equal(await split.inputValue(), "val");
  await button(panel, "Export JSON").click();
  const recipe = JSON.parse(
    await panel.getByRole("textbox", { name: "Slice JSON" }).inputValue(),
  );
  assert.equal(recipe.name, name);
  assert.equal(recipe.datasetId, datasetId);
  assert.equal(recipe.filters.split, "val");
  await button(panel, "Done").click();
  await rejectMismatchedSlice(page, panel, recipe);
}

export async function j3({ page, baseURL }) {
  await page.goto(baseURL + "/#/quality");
  const row = page.getByRole("row", {
    name: /Aster harbor · aerial annotation quality demo/,
  });
  const open = row.getByRole("link", { name: "Details", exact: true });
  const qualityURL = new URL(await open.getAttribute("href"), page.url());
  assert.match(qualityURL.hash, /[?&]tab=quality(?:&|$)/);
  await open.click();
  const dimensions = page.locator(".quality-dimensions");
  await dimensions.waitFor();
  const meters = dimensions.getByRole("meter");
  assert.equal(await meters.count(), 5);
  assert.equal(await dimensions.locator("svg").count(), 5);
  for (const card of await dimensions.locator("article").all()) {
    const value = Number(await card.getByRole("meter").getAttribute("value"));
    assert.ok(value >= 0 && value <= 100);
    const bar = card.locator("svg .quality-meter-value");
    assert.equal(await bar.getAttribute("stroke-dasharray"), `${value} 100`);
  }
  await page.locator(".quality-score-gauge svg .quality-gauge-value").waitFor();
  const findings = page.getByRole("region", { name: "Quality findings" });
  const all = await findings.locator(".quality-issue").count();
  await button(dimensions, "Uniqueness").click();
  const filtered = await findings
    .locator(".quality-issue p.small")
    .allTextContents();
  assert.ok(filtered.length > 0 && filtered.length < all);
  assert.ok(filtered.every((value) => value === "Uniqueness"));
  const evidence = JSON.parse(
    await findings.locator(".quality-measurement pre").innerText(),
  );
  assert.ok(Object.keys(evidence).length > 0);

  await findings.getByRole("link", { name: "Inspect source files" }).click();
  await page.locator("table .file-name a").first().waitFor();
  assert.equal(page.url(), qualityURL.href.replace("tab=quality", "tab=files"));
  await page.goBack();
  await findings
    .getByRole("link", { name: "Inspect dataset evidence" })
    .click();
  await page.getByRole("region", { name: "Evidence filters" }).waitFor();
  assert.equal(
    page.url(),
    qualityURL.href.replace("tab=quality", "tab=evidence"),
  );
  await page.goBack();
  await button(dimensions, "Uniqueness").click();
  await findings.locator(".quality-measurement pre").waitFor();
}
