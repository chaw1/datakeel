// Serve this checkout's web app on loopback, then run:
// node web/scripts/episode-review-smoke.mjs http://127.0.0.1:5173
import assert from "node:assert/strict";
import { Buffer } from "node:buffer";
import { cpus, platform, arch } from "node:os";

import { chromium } from "playwright";

import { localBase } from "./screenshots-helpers.mjs";
import { percentile } from "./workbench-helpers.mjs";

const base = localBase(process.argv[2]);
const versionPair = ["v1", "v2"];
const target = "f3";
const dataset = {
  id: "d",
  name: "Episode review",
  created_at: 1700000000,
  file_count: 11,
  metadata: {},
  compliance: {},
  template: null,
};
function file(id, version) {
  const changed = version === "v2" && id !== "f10";
  return {
    id,
    filename: `recording-${id}.mp4`,
    size: changed ? 120 : 100,
    sha256: (changed ? "b" : "a").repeat(64),
    metadata: {},
    modality: "video",
    source_version: version,
    annotation_count: 0,
    label_count: 0,
    lineage_refs: [],
  };
}
const versions = versionPair.map((version, i) => ({
  id: version,
  created_at: dataset.created_at + i,
  file_count: 11,
  manifest: Array.from({ length: 11 }, (_, j) => {
    const item = file(`f${j}`, version);
    return {
      id: item.id,
      filename: item.filename,
      sha256: item.sha256,
      modality: item.modality,
      metadata: item.metadata,
      size: item.size,
      media: {
        source_start_ms: 0,
        issues: [],
        history: [],
        probe: {
          duration_ms: 12000,
          width: 160,
          height: 120,
          frame_rate: 30,
          rotation: 0,
          codec: "h264",
          format: "mp4",
          audio_tracks: 1,
          sample_rate: 16000,
          channels: 1,
        },
      },
    };
  }),
}));
const counts = {
  added: 0,
  removed: 0,
  metadata_changed: 0,
  content_changed: 10,
  unchanged: 1,
};
const summary = {
  annotation_count: 0,
  label_count: 0,
  quality_score: 90,
  evidence_decisions: {},
  quality_basis: "mean_file_quality",
};
function diff(query) {
  assert.deepEqual([query.get("before"), query.get("after")], versionPair);
  const category = query.get("category") ?? "content_changed";
  const limit = Number(query.get("limit"));
  const offset = Number(query.get("offset"));
  assert.ok(limit >= 1 && limit <= 50 && offset >= 0);
  const files = Array.from({ length: counts[category] }, (_, i) => {
    const id = category === "unchanged" ? "f10" : `f${i}`;
    return {
      file_id: id,
      category,
      before: file(id, "v1"),
      after: file(id, "v2"),
    };
  });
  return {
    dataset_id: "d",
    before_version: "v1",
    after_version: "v2",
    counts,
    before_summary: summary,
    after_summary: summary,
    files: files.slice(offset, offset + limit),
    next_offset: null,
  };
}
const plan = {
  id: "release-2",
  action_type: "publish_release",
  operation_id: "operation-2",
  canonical_params: {
    dataset_id: "d",
    version_id: "v2",
    tag: "v1.0.0",
    notes: "",
    delivery_review: { split_id: "1".repeat(64), baseline_version_id: "v1" },
  },
  status: "PREPARED",
  actor: "local",
  created_at: new Date().toISOString(),
  expires_at: new Date(Date.now() + 900000).toISOString(),
  external: false,
  reversible: false,
  plan_digest: "c".repeat(64),
  target_digest: "d".repeat(64),
  state_digest: "e".repeat(64),
  impact: { object_count: 1, total_bytes: 120, external: false },
  manifest: { objects: [], truncated: false, total_bytes: 120 },
  context: {
    actor: "local",
    scopes: ["*"],
    max_bytes: 1000000,
    max_objects: 1000,
    ttl_seconds: 900,
  },
};
const source = {
  schema_version: "episode-witness-v1",
  dataset_id: "d",
  source_version: "v2",
  complete: true,
  witnesses: Array.from({ length: 10000 }, (_, i) => {
    const pair = Math.floor(i / 2);
    return {
      id: `w${i}`,
      asset_id: target,
      pair_id: `p${pair}`,
      source_id: target,
      track_id: i % 2 ? "B" : "A",
      clock_kind: "container",
      start_tick: String(pair * 2),
      end_tick: String(pair * 2 + 1),
      ticks_per_second: "1000",
      status: "overlap",
    };
  }),
};
const payload = Buffer.from(JSON.stringify(source));
assert.ok(payload.length <= 2 * 1024 * 1024);

function mockReads(plans) {
  return new Map(
    Object.entries({
      "/api/datasets": [dataset],
      "/api/datasets/d": dataset,
      "/api/datasets/d/files": versions[1].manifest,
      "/api/datasets/d/versions": versions,
      "/api/lineage/graph": {
        nodes: [],
        edges: [],
        events: [],
        truncated: false,
      },
      "/api/production/workbench": {
        actor: "local",
        zero_users: true,
        effective_scopes: { scopes: ["*"] },
      },
      "/api/approvals": plans,
      "/api/actions/runs": [],
      "/api/tasks": [],
      "/api/datasets/d/datasheets": [],
      "/api/datasets/d/releases": [],
      "/api/datasets/d/versions/v2/training/splits": [],
    }),
  );
}
async function intercept(context, plans) {
  const state = {
    reviewing: false,
    violations: [],
    baselineQueries: 0,
    reviewNonGets: 0,
    reviewRequests: [],
  };
  const fixtures = mockReads(plans);
  await context.route("**/*", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();
    if (state.reviewing && method !== "GET") state.reviewNonGets++;
    try {
      assert.equal(url.origin, base.origin);
      if (
        url.pathname === "/api/evidence/query" &&
        method === "POST" &&
        !state.reviewing
      ) {
        assert.equal(request.postDataJSON().dataset_id, "d");
        state.baselineQueries++;
        return await route.fulfill({
          json: { items: [], total: 0, next_cursor: null, truncated: false },
        });
      }
      assert.equal(method, "GET");
      assert.notEqual(request.resourceType(), "media");
      if (!url.pathname.startsWith("/api/")) return await route.continue();
      if (state.reviewing) state.reviewRequests.push(url.pathname);
      if (url.pathname === "/api/datasets/d/diff")
        return await route.fulfill({ json: diff(url.searchParams) });
      if (
        url.pathname === "/api/datasets/d/report" ||
        url.pathname === "/api/datasets/d/quality"
      )
        return await route.fulfill({
          status: 404,
          json: { detail: "No report" },
        });
      assert.ok(fixtures.has(url.pathname), "Unexpected API or media read");
      return await route.fulfill({ json: fixtures.get(url.pathname) });
    } catch (error) {
      state.violations.push(`${method} ${url.pathname}: ${error.message}`);
      return route.abort("blockedbyclient");
    }
  });
  return state;
}

// Time trusted inputs from the browser event timestamp through a changed DOM and
// one more animation frame, so queuing, React commit and a paint opportunity count.
async function observe(page) {
  await page.evaluate(() => {
    const root = globalThis;
    const viewport = "[data-episode-scroll]";
    const row = "[data-episode-row]";
    const doc = root.document;
    const probe = { peakRows: 0, wheel: [], click: [], error: "" };
    root.episodeProbe = probe;
    const observer = new root.MutationObserver(() => {
      probe.peakRows = Math.max(
        probe.peakRows,
        doc.querySelectorAll(row).length,
      );
    });
    observer.observe(doc.body, { childList: true, subtree: true });
    function afterCommit(event, samples, matches) {
      if (!event.isTrusted) return;
      function frame() {
        if (root.performance.now() - event.timeStamp > 2000) {
          probe.error = "Input did not update the target";
          return;
        }
        if (matches())
          root.requestAnimationFrame(() =>
            samples.push(root.performance.now() - event.timeStamp),
          );
        else root.requestAnimationFrame(frame);
      }
      root.requestAnimationFrame(frame);
    }
    doc.addEventListener(
      "wheel",
      (event) => {
        const view = event.target.closest(viewport);
        if (!view) return;
        const { top, first } = probe.beforeWheel;
        afterCommit(
          event,
          probe.wheel,
          () =>
            view.scrollTop !== top &&
            view.querySelector(row)?.dataset.episodeRow !== first,
        );
      },
      { capture: true, passive: true },
    );
    doc.addEventListener(
      "click",
      (event) => {
        const id = event.target.closest(row)?.dataset.episodeRow;
        if (!id) return;
        afterCommit(
          event,
          probe.click,
          () =>
            doc.querySelector("[data-episode-detail]")?.dataset
              .episodeDetail === id,
        );
      },
      true,
    );
  });
}
async function benchmark(page) {
  const viewport = page.locator("[data-episode-scroll]");
  assert.equal(await viewport.getAttribute("aria-rowcount"), "10000");
  const bounds = await viewport.boundingBox();
  const width = page.viewportSize().width;
  assert.ok(
    bounds.x >= 0 && bounds.x + bounds.width <= width + 1,
    `Timeline extends beyond the ${width}px viewport`,
  );
  const samples = 30;
  for (let i = 1; i <= samples; i++) {
    await viewport.scrollIntoViewIfNeeded();
    const area = await viewport.boundingBox();
    await page.mouse.move(area.x + area.width / 2, area.y + area.height / 2);
    await viewport.evaluate((node) => {
      globalThis.episodeProbe.beforeWheel = {
        top: node.scrollTop,
        first: node.querySelector("[data-episode-row]")?.dataset.episodeRow,
      };
    });
    await page.mouse.wheel(0, 900 + i * 13);
    await measured(page, "wheel", i);
    const point = await viewport.evaluate((node) => {
      const bounds = node.getBoundingClientRect();
      const detail = globalThis.document.querySelector("[data-episode-detail]")
        ?.dataset.episodeDetail;
      for (const button of node.querySelectorAll(
        "[data-episode-row] [role=gridcell]:first-child button",
      )) {
        const { x, y, width, height } = button.getBoundingClientRect();
        const midX = x + width / 2;
        const midY = y + height / 2;
        if (
          midY >= bounds.top &&
          midY < bounds.bottom &&
          button.closest("[data-episode-row]").dataset.episodeRow !== detail &&
          button.contains(globalThis.document.elementFromPoint(midX, midY))
        )
          return { x: midX, y: midY };
      }
      throw new Error("No visible selectable event");
    });
    await page.mouse.click(point.x, point.y);
    await measured(page, "click", i);
  }
  await viewport.focus();
  await page.keyboard.press("End");
  await viewport.locator('[aria-rowindex="10000"]').waitFor();
  await page.keyboard.press("Home");
  await viewport.locator('[aria-rowindex="1"]').waitFor();
  const result = await page.evaluate(() => globalThis.episodeProbe);
  const wheelP95 = percentile(result.wheel);
  const selectionP95 = percentile(result.click);
  assert.ok(
    result.peakRows >= 1 && result.peakRows <= 100,
    JSON.stringify(result),
  );
  assert.ok(
    wheelP95 < 100 && selectionP95 < 100,
    JSON.stringify({ wheelP95, selectionP95 }),
  );
  return {
    wheelSamples: samples,
    selectionSamples: samples,
    wheelP95,
    selectionP95,
    peakRows: result.peakRows,
  };
}
async function measured(page, name, count) {
  const handle = await page.waitForFunction(
    ([name, count]) =>
      globalThis.episodeProbe.error ||
      globalThis.episodeProbe[name].length === count,
    [name, count],
  );
  assert.equal(
    await handle.jsonValue(),
    true,
    `Missing committed ${name} sample ${count}`,
  );
  await handle.dispose();
}
async function upload(page, buffer) {
  await page.locator("input[data-episode-input]").setInputFiles({
    name: "witness.json",
    mimeType: "application/json",
    buffer,
  });
}
async function run(browser, width, locale) {
  const context = await browser.newContext({
    viewport: { width, height: width === 390 ? 844 : 900 },
    locale,
    serviceWorkers: "block",
    reducedMotion: "reduce",
  });
  const state = await intercept(context, locale === "en" ? [plan] : []);
  await context.addInitScript(
    (locale) => globalThis.localStorage.setItem("datakeel.locale", locale),
    locale,
  );
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  page.on("pageerror", (e) => state.violations.push(e.message));
  page.on("console", (message) => {
    if (
      message.type() === "error" &&
      !message.text().startsWith("Failed to load resource")
    )
      state.violations.push(message.text());
  });
  try {
    await page.goto(new URL("/#/object/dataset/d?tab=versions", base).href);
    const compare = page.locator(".version-compare");
    await compare.locator('button[type="submit"]').waitFor();
    state.reviewing = true;
    await compare.locator('button[type="submit"]').click();
    await compare.locator("[data-changes-only]").check();
    await compare.locator('button[data-category="content_changed"]').click();
    const targetRow = compare.locator(`button[data-review-file="${target}"]`);
    await targetRow.focus();
    await page.keyboard.press("j");
    await page.waitForFunction(
      () => globalThis.document.activeElement?.dataset.reviewFile === "f4",
    );
    await page.keyboard.press("k");
    await page.waitForFunction(
      () => globalThis.document.activeElement?.dataset.reviewFile === "f3",
    );
    const returnY = await page.evaluate(() => globalThis.scrollY);
    await page.keyboard.press("Enter");
    await observe(page);
    const input = page.locator("input[data-episode-input]");
    await input.waitFor({ state: "attached" });
    const sides = page.locator(".version-review-sides section");
    assert.equal(await sides.count(), 2);
    for (const [i, pin] of versionPair.entries()) {
      const summary = await sides.nth(i).textContent();
      assert.ok(
        summary.includes(pin) && summary.includes(file(target, pin).filename),
      );
      assert.ok(summary.includes(file(target, pin).sha256));
    }
    for (const override of [
      { dataset_id: "other" },
      { source_version: "v3" },
      {
        witnesses: [
          { ...source.witnesses[0], asset_id: "outside" },
          { ...source.witnesses[1], asset_id: "outside" },
        ],
      },
    ]) {
      await upload(
        page,
        Buffer.from(
          JSON.stringify({
            ...source,
            witnesses: source.witnesses.slice(0, 2),
            ...override,
          }),
        ),
      );
      const mismatch = page.locator("[data-episode-error]");
      await mismatch.waitFor();
      assert.match(
        await mismatch.innerText(),
        locale === "en" ? /does not match/iu : /资料不匹配/u,
      );
      assert.equal(await page.locator("[data-episode-row]").count(), 0);
    }
    await upload(page, payload);
    await page.locator("[data-episode-row]").first().waitFor();
    const middle = page.locator("[data-episode-scroll]");
    await middle.focus();
    await page.keyboard.press("ArrowRight");
    await page.locator('[data-episode-detail="w1"]').waitFor();
    assert.equal(await page.locator("[data-episode-detail] dl").count(), 2);
    await page.keyboard.press("Home");
    const timings = await benchmark(page);
    assert.equal(await page.locator(".approval-sheet").count(), 0);
    await compare.locator("[data-review-back]").click();
    await page.waitForFunction(
      () => globalThis.document.activeElement?.dataset.reviewFile === "f3",
    );
    assert.equal(
      await compare.locator("[data-changes-only]").isChecked(),
      true,
    );
    assert.equal(
      await compare
        .locator('button[data-category="content_changed"]')
        .getAttribute("aria-pressed"),
      "true",
    );
    const returnError = Math.abs(
      returnY - (await page.evaluate(() => globalThis.scrollY)),
    );
    assert.ok(returnError <= 2, `Return scroll changed by ${returnError}px`);
    await compare.locator("[data-review-entry]").click();
    if (locale === "en") {
      await compare.locator('a[href="#/approvals?plan=release-2"]').click();
      await page
        .locator(".approval-sheet")
        .getByText(plan.plan_digest, { exact: true })
        .waitFor();
    } else {
      await compare.locator("[data-open-candidate]").click();
      assert.equal(
        await page.evaluate(() =>
          globalThis.document.activeElement?.matches(".delivery-review h3"),
        ),
        true,
      );
      assert.equal(
        await page
          .locator(".delivery-review .version-snapshot-card select")
          .first()
          .inputValue(),
        "v2",
      );
    }
    assert.deepEqual(state.violations, []);
    return {
      width,
      locale,
      ...timings,
      returnScrollDeltaPx: returnError,
      entry: locale === "en" ? "approval" : "candidate",
      initialReadOnlyQueries: state.baselineQueries,
      reviewApiReads: state.reviewRequests.length,
      reviewNonGetRequests: state.reviewNonGets,
    };
  } catch (error) {
    throw new Error(
      `${width}px ${locale}: ${error.message}; requests/errors: ${JSON.stringify(state.violations)}; evidence: ${await page.locator(".episode-evidence, [role=alert]").allInnerTexts()}`,
      { cause: error },
    );
  } finally {
    await context.close();
  }
}

const browser = await chromium.launch({
  headless: true,
  ...(platform() === "darwin" ? { channel: "chrome" } : {}),
});
try {
  const profiles = [];
  for (const [width, locale] of [
    [1280, "en"],
    [390, "zh"],
  ])
    profiles.push(await run(browser, width, locale));
  process.stdout.write(
    JSON.stringify(
      {
        platform: platform(),
        arch: arch(),
        cpu: cpus()[0]?.model,
        browser: browser.version(),
        node: process.version,
        witnesses: source.witnesses.length,
        bytes: payload.length,
        profiles,
      },
      null,
      2,
    ) + "\n",
  );
} finally {
  await browser.close();
}
