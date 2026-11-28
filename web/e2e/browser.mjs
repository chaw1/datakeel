// Resolve an already installed driver. Nothing in this suite installs packages or browsers.
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { delimiter, join } from "node:path";

const require = createRequire(import.meta.url);
function resolveDriver() {
  const candidates = ["playwright", "playwright-core"];
  const globalModules = process.env.DATAKEEL_E2E_GLOBAL_MODULES;
  if (globalModules)
    candidates.push(
      join(globalModules, "playwright"),
      join(globalModules, "playwright-core"),
    );
  if (process.env.DATAKEEL_E2E_PYTHON_DRIVER)
    candidates.push(process.env.DATAKEEL_E2E_PYTHON_DRIVER);

  for (const candidate of candidates) {
    let entry;
    try {
      entry = require.resolve(candidate);
    } catch (error) {
      if (error.code === "MODULE_NOT_FOUND") continue;
      throw error;
    }
    const { chromium } = require(entry);
    if (chromium) return { chromium, entry };
  }
  throw new Error(
    "No installed Playwright driver found in web/node_modules, global npm modules or the Python playwright distribution.",
  );
}

function systemBrowsers() {
  const candidates = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
  ];
  for (const dir of process.env.PATH.split(delimiter)) {
    for (const name of [
      "chromium",
      "chromium-browser",
      "google-chrome",
      "google-chrome-stable",
    ])
      candidates.push(join(dir, name));
  }
  return candidates.filter((path) => existsSync(path));
}

export async function launch() {
  const { chromium, entry } = resolveDriver();
  const installed = chromium.executablePath();
  const override = process.env.DATAKEEL_E2E_CHROMIUM;
  const options = {
    headless: true,
    args: [
      "--disable-background-networking",
      "--no-proxy-server",
      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    ],
  };
  // An explicit choice must succeed. Automatic discovery can recover from a broken installation.
  const candidates = override
    ? [override]
    : [
        ...(existsSync(installed) ? [installed] : []),
        undefined,
        ...systemBrowsers(),
      ];
  const failures = [];
  for (const executablePath of new Set(candidates)) {
    const executable = executablePath ?? "Playwright headless shell";
    try {
      const browser = await chromium.launch({ ...options, executablePath });
      return { browser, driver: entry, executable };
    } catch (error) {
      failures.push(executable + ": " + error.message.split("\n")[0]);
    }
  }
  throw new Error(
    "Could not launch local Chromium. Set DATAKEEL_E2E_CHROMIUM to a working executable.\n" +
      failures.join("\n"),
  );
}
