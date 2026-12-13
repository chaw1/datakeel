// Use a fresh loopback Datakeel home. Run from the repository root.
// node web/scripts/dataset-delivery-smoke.mjs http://127.0.0.1:8773 artifacts/dataset-delivery
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "playwright";

import { appearance, localBase } from "./screenshots-helpers.mjs";

const base = localBase(process.argv[2]);
assert.ok(process.argv[3], "Pass an evidence output directory");
const output = path.resolve(process.argv[3]);
const repository = fileURLToPath(new URL("../../", import.meta.url));
const sample = "warehouse-leakage-sample";
await mkdir(output, { recursive: true });
const staging = await mkdtemp(path.join(output, "import-"));
const fixture = path.join(staging, sample);
execFileSync(
  "uv",
  [
    "run",
    "--no-sync",
    "python",
    "-m",
    "zipfile",
    "-e",
    path.join(repository, "docs/samples", sample + ".zip"),
    staging,
  ],
  { cwd: repository },
);

const browser = await chromium.launch({
  headless: true,
  ...(process.platform === "darwin" ? { channel: "chrome" } : {}),
});
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
  reducedMotion: "reduce",
  acceptDownloads: true,
  serviceWorkers: "block",
});
const failures = [];
await context.route("**/*", async (route) => {
  const url = new URL(route.request().url());
  if (url.origin === base.origin) {
    await route.continue();
  } else {
    failures.push(`External request: ${url.origin}`);
    await route.abort("blockedbyclient");
  }
});
const page = await context.newPage();
page.setDefaultTimeout(25_000);
page.on("pageerror", (error) => failures.push(error.message));

async function read(route) {
  const response = await context.request.get(new URL(route, base).href, {
    maxRedirects: 0,
  });
  assert.ok(response.ok(), `${route}: ${response.status()}`);
  return response.json();
}

function region(name = "Dataset delivery review") {
  return page.getByRole("region", { name, exact: true });
}

async function checkCandidate(state) {
  const review = region();
  await review
    .getByRole("button", { name: "Check imported splits", exact: true })
    .click();
  await review.locator(`[data-delivery-status="${state}"]`).waitFor();
}

async function capture(view, filename) {
  await view.evaluate(async (element) => {
    await Promise.all(
      Array.from(element.querySelectorAll("img"), (image) => image.decode()),
    );
  });
  await view.screenshot({ path: path.join(output, filename) });
}

try {
  await page.goto(`${base.origin}/#/datasets`);
  await appearance(page, "en", "light");
  await page
    .getByRole("button", { name: "Import images", exact: true })
    .click();
  await page.getByLabel("Choose image folder").setInputFiles(fixture);
  await page.getByLabel("Dataset name").fill("Warehouse images");
  const importPanel = region("Import images");
  await importPanel.getByRole("heading", { name: "Folder preview" }).waitFor();
  await importPanel.getByText("2 with captions", { exact: true }).waitFor();
  await capture(
    importPanel.locator(".import-preview"),
    "dataset-import-en.png",
  );
  await appearance(page, "zh", "light");
  await capture(
    region("导入图片").locator(".import-preview"),
    "dataset-import-zh.png",
  );
  await appearance(page, "en", "light");
  await page
    .getByRole("button", { name: "Import dataset", exact: true })
    .click();
  await page.waitForURL(/#\/object\/dataset\/[^?]+\?tab=versions/);
  const datasetId = decodeURIComponent(
    new URL(page.url()).hash.split("/")[3].split("?")[0],
  );
  const versionsRoute = `/api/datasets/${encodeURIComponent(datasetId)}/versions`;
  const [source] = await read(versionsRoute);
  assert.equal(source.file_count, 3);
  assert.equal(
    source.manifest.filter((file) => file.metadata.split === "test").length,
    2,
  );

  await checkCandidate("blocked");
  for (const signal of ["Identical content", "Similar images"]) {
    await region()
      .getByText(signal + " · Distance 0", { exact: true })
      .waitFor();
  }
  assert.equal(
    await region().getByText("forklift", { exact: true }).count(),
    2,
  );
  const pair = await region()
    .locator("img")
    .evaluateAll(async (photos) =>
      Promise.all(
        photos.map(async (photo) => {
          await photo.decode();
          return [photo.naturalWidth, photo.naturalHeight];
        }),
      ),
    );
  assert.deepEqual(pair, [
    [960, 722],
    [960, 722],
  ]);
  await capture(region(), "dataset-delivery-en.png");
  await appearance(page, "zh", "light");
  await capture(region(/交付审查/), "dataset-delivery-zh.png");
  await appearance(page, "en", "light");

  await region()
    .getByRole("checkbox", { name: /Exclude .*loading-bay-copy/ })
    .first()
    .check();
  await region()
    .getByRole("button", { name: "Review corrected version", exact: true })
    .click();
  await region()
    .getByRole("button", { name: "Execute action", exact: true })
    .click();
  await region()
    .getByText(/Corrected version created/)
    .waitFor();
  const versions = await read(versionsRoute);
  const corrected = versions.find((item) => item.id !== source.id);
  assert.equal(corrected?.file_count, 2);
  assert.equal(versions.find((item) => item.id === source.id)?.file_count, 3);
  assert.ok(
    corrected.manifest.every(
      (item) => !item.filename.includes("loading-bay-copy"),
    ),
  );
  await checkCandidate("ready");

  const reviewed = region();
  await reviewed
    .getByText("Sign and deliver this candidate", { exact: true })
    .click();
  await reviewed
    .getByLabel("Semantic version tag", { exact: true })
    .fill("v1.0.0");
  await reviewed
    .getByRole("button", { name: "Review release plan", exact: true })
    .click();
  const approve = reviewed.getByRole("button", {
    name: "Approve and publish release",
    exact: true,
  });
  await approve.waitFor();
  const releases = `/api/datasets/${encodeURIComponent(datasetId)}/releases`;
  assert.deepEqual(await read(releases), []);
  await approve.click();
  const download = reviewed.getByRole("button", {
    name: "Export delivery package",
    exact: true,
  });
  await download.waitFor();
  const [release] = await read(releases);
  assert.equal(release.version_id, corrected.id);
  assert.equal(release.metadata.delivery_review.baseline_version_id, source.id);
  assert.equal(release.metadata.delivery_review.sample_count, 2);
  assert.equal(release.metadata.delivery_review.leakage_pairs, 0);
  const event = page.waitForEvent("download");
  await download.click();
  const archive = path.join(output, "delivery.tar.gz");
  await (await event).saveAs(archive);
  const raw = execFileSync(
    "uv",
    [
      "run",
      "--no-sync",
      "datakeel",
      "reconcile",
      archive,
      "--manifest",
      "MANIFEST.json",
      "--json",
    ],
    {
      cwd: repository,
      env: {
        PATH: process.env.PATH,
        DATAKEEL_DATABASE_URL: "unsupported://offline",
        NO_COLOR: "1",
      },
      encoding: "utf8",
    },
  );
  const receipt = JSON.parse(raw);
  assert.equal(receipt.categories.length, 6);
  assert.ok(receipt.categories.every((category) => category.passed));
  assert.deepEqual(failures, []);
  await writeFile(
    path.join(output, "report.json"),
    JSON.stringify(
      { source: source.id, corrected: corrected.id, release, receipt },
      null,
      2,
    ),
  );
  process.stdout.write(
    "Browser import, leakage correction, human approval and offline delivery verification passed.\n",
  );
} catch (error) {
  await page.screenshot({
    path: path.join(output, "failure.png"),
    fullPage: true,
  });
  throw error;
} finally {
  await browser.close();
}
