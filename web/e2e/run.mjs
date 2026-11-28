import assert from "node:assert/strict";
import { rename, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { performance } from "node:perf_hooks";
import { launch } from "./browser.mjs";
import { observe } from "./guard.mjs";
import { j1, j8, j9, j10 } from "./navigation.mjs";
import { j2, j3, j4 } from "./review.mjs";
import { j5, j6, j7 } from "./operations.mjs";

const [baseURL, datasetId, artifacts] = process.argv.slice(2);
assert.match(
  baseURL,
  /^http:\/\/127\.0\.0\.1:\d+$/u,
  "Expected the isolated API origin",
);
const profiles = {
  desktop: { viewport: { width: 1366, height: 900 } },
  mobile: {
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  },
};
const journeys = [
  ["J1", "Workbench and navigation", j1],
  ["J2", "Evidence and saved slices", j2],
  ["J3", "Quality and drill-down", j3],
  ["J4", "Versions and signed delivery", j4],
  ["J5", "Workflows and human approval", j5],
  ["J6", "Traces and evaluations", j6],
  ["J7", "Agent, Copilot and memory", j7],
  ["J8", "Ask Data and knowledge graph", j8],
  ["J9", "Lazy chunks and static aliases", j9],
  ["J10", "Global guard, language and theme", j10],
];
const report = { status: "running", baseURL, profiles, results: [] };
const output = join(artifacts, "report.json");

async function persist() {
  await writeFile(output + ".tmp", JSON.stringify(report, null, 2) + "\n");
  await rename(output + ".tmp", output);
}

async function exercise(browser, profile, [id, name, action]) {
  const started = performance.now();
  const context = await browser.newContext({
    ...profiles[profile],
    baseURL,
    locale: "en-US",
    timezoneId: "UTC",
    colorScheme: "light",
    reducedMotion: "reduce",
    serviceWorkers: "block",
    storageState: {
      cookies: [],
      origins: [
        {
          origin: baseURL,
          localStorage: [
            { name: "datakeel.locale", value: "en" },
            { name: "dk-theme", value: "light" },
          ],
        },
      ],
    },
  });
  context.setDefaultTimeout(30_000);
  const result = {
    id,
    name,
    profile,
    status: "passed",
    routes: [],
    findings: [],
    failedRequests: [],
  };
  try {
    await observe(context, baseURL, result);
    const page = await context.newPage();
    try {
      const extra = await action({
        page,
        baseURL,
        profile,
        datasetId,
        artifacts,
      });
      if (extra) result.extraScreenshot = extra;
      await page.waitForLoadState("networkidle");
    } catch (error) {
      result.error = error.stack ?? String(error);
    } finally {
      const file = join(artifacts, profile + "-" + id + ".png");
      try {
        await page.screenshot({
          path: file,
          animations: "disabled",
          timeout: 10_000,
        });
        result.screenshot = file;
      } catch (error) {
        result.screenshotError = String(error);
      }
    }
  } finally {
    await context.close();
  }
  if (id === "J10") {
    result.guardFailures = report.results
      .filter((item) => item.profile === profile && item.findings.length)
      .map((item) => item.id);
  }
  if (
    result.findings.length ||
    result.error ||
    result.screenshotError ||
    result.guardFailures?.length
  )
    result.status = "failed";
  result.durationMs = Math.round(performance.now() - started);
  report.results.push(result);
  process.stdout.write(
    `${profile} ${id} ${result.status} ${result.durationMs}ms\n`,
  );
  await persist();
}

let browser;
try {
  const launched = await launch();
  browser = launched.browser;
  report.browser = {
    version: browser.version(),
    executable: launched.executable,
    driver: launched.driver,
  };
  for (const profile of Object.keys(profiles)) {
    for (const journey of journeys) await exercise(browser, profile, journey);
  }
  report.status = report.results.every((item) => item.status === "passed")
    ? "passed"
    : "failed";
} catch (error) {
  report.status = "failed";
  report.error = error.stack ?? String(error);
} finally {
  await browser?.close();
  await persist();
}
process.exitCode = report.status === "passed" ? 0 : 1;
