// Copyright 2026 Datakeel contributors
// SPDX-License-Identifier: Apache-2.0

import assert from "node:assert/strict";
import { createHash } from "node:crypto";

async function reviewPair(page, fixture) {
  const review = page.getByRole("region", { name: "Dataset delivery review" });
  await review.getByText("Ready for release review", { exact: true }).waitFor();
  const candidate = review.locator(
    '.version-snapshot-card[data-baseline="false"] select',
  );
  const baseline = review.locator(
    '.version-snapshot-card[data-baseline="true"] select',
  );
  assert.equal(await candidate.inputValue(), fixture.candidate.id);
  assert.equal(await baseline.inputValue(), fixture.baseline.id);

  const distribution = review.locator(".delivery-partition-chart");
  await distribution.locator("tbody td strong").nth(5).waitFor();
  for (const [name, counts] of [
    ["Train", ["1", "1"]],
    ["Validation", ["0", "0"]],
    ["Test", ["2", "1"]],
  ]) {
    const row = distribution
      .getByRole("row")
      .filter({ has: page.getByRole("rowheader", { name, exact: true }) });
    assert.deepEqual(await row.locator("td strong").allTextContents(), counts);
  }

  const compare = page.getByRole("region", { name: "Compare versions" });
  await compare.getByLabel("Before version").selectOption(fixture.baseline.id);
  await compare.getByLabel("After version").selectOption(fixture.candidate.id);
  await compare.getByRole("button", { name: "Compare versions" }).click();
  await compare.locator(".version-summary").waitFor();
  assert.equal(await compare.locator(".version-summary dd").count(), 4);
  await compare.getByRole("button", { name: "Removed · 1" }).click();
  await compare.getByRole("rowheader", { name: /duplicate\.png/ }).waitFor();
  for (const [baselineFlag, version] of [
    [false, fixture.candidate],
    [true, fixture.baseline],
  ]) {
    const card = review.locator(
      `.version-snapshot-card[data-baseline="${baselineFlag}"]`,
    );
    await card.locator(".version-fingerprint summary").click();
    const hash = card.locator(".version-fingerprint code");
    const expected = createHash("sha256")
      .update(JSON.stringify(version.manifest))
      .digest("hex");
    assert.equal(await hash.innerText(), expected);
  }
  return review;
}

export async function j4({ page, baseURL, profile }) {
  const collection = await page.request.get(baseURL + "/api/datasets", {
    maxRedirects: 0,
  });
  assert.equal(collection.status(), 200);
  const dataset = (await collection.json()).find(
    (item) => item.name === "E2E delivery review",
  );
  assert.ok(dataset, "Missing E2E delivery review seed");
  const versions = await page.request.get(
    baseURL + `/api/datasets/${dataset.id}/versions`,
    { maxRedirects: 0 },
  );
  assert.equal(versions.status(), 200);
  const snapshots = await versions.json();
  assert.equal(snapshots.length, 2);
  const fixture = {
    candidate: snapshots.find((item) => item.file_count === 2),
    baseline: snapshots.find((item) => item.file_count === 3),
  };
  assert.ok(fixture.candidate && fixture.baseline);

  await page.goto(baseURL + `/#/object/dataset/${dataset.id}?tab=versions`);
  const review = await reviewPair(page, fixture);
  await review
    .getByText("Sign and deliver this candidate", { exact: true })
    .click();
  const tag = profile === "desktop" ? "1.0.0" : "1.0.1";
  await review.getByLabel("Semantic version tag").fill(tag);
  await review.getByRole("button", { name: "Review release plan" }).click();
  await review
    .getByRole("button", { name: "Approve and publish release" })
    .click();
  const receipt = review.getByRole("region", { name: "Receipt" });
  await receipt.getByText("Signed delivery review", { exact: true }).waitFor();
  const detail = receipt.getByRole("article", { name: "Release details" });
  await detail.getByRole("heading", { name: tag }).waitFor();
  assert.match(
    await detail.locator(".version-summary code").innerText(),
    /^[0-9a-f]{64}$/,
  );
  await detail.getByText("Inspect frozen files", { exact: true }).click();
  assert.equal(
    JSON.parse(await detail.locator("details pre").first().innerText()).length,
    2,
  );
  const auditLink = receipt.getByRole("link", {
    name: "Open signed release receipt",
  });
  const href = await auditLink.getAttribute("href");
  const [runId, releaseId] = await receipt
    .locator(".delivery-receipt-ids dd")
    .allTextContents();
  assert.equal(href, `#/object/action_run/${runId}?tab=facts`);
  await auditLink.click();
  const record = page.locator("#object-section-source-record");
  await record.getByText("Properties", { exact: true }).click();
  const action = JSON.parse(await record.locator("pre").innerText());
  assert.equal(action.id, runId);
  assert.equal(action.status, "SUCCEEDED");
  assert.ok(
    action.receipt.outputs.some(
      (asset) => asset.asset_type === "release" && asset.asset_id === releaseId,
    ),
  );
}
