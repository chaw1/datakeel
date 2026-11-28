import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { I18nProvider } from "../../i18n/I18nProvider";
import { useI18n } from "../../i18n/useI18n";

import { GovernanceLabPanel } from "./GovernanceLabPanel";
import { TraceTreeView } from "./TraceTreeView";

import type {
  PolicyPreview,
  RoutingPreview,
  TraceTreeSpan,
} from "./governanceInsightsApi";

const hash = (digit: string) => "sha256:" + digit.repeat(64);
const spanKey = (digit: string) => "1".repeat(32) + "/" + digit.repeat(16);
const root: TraceTreeSpan = {
  id: spanKey("1"),
  parent_id: null,
  correlation_id: hash("a"),
  kind: "root",
  name: "datakeel.accounting_group",
  status: "observed",
  duration_ms: 100,
  links: [],
};
const specialist: TraceTreeSpan = {
  ...root,
  id: spanKey("2"),
  parent_id: root.id,
  correlation_id: hash("b"),
  kind: "agent",
  name: "catalog-analyst",
  status: "incomplete",
  links: [spanKey("3")],
  events: [
    {
      name: "datakeel.tool.started",
      label: "search_files",
      correlation_id: hash("d"),
    },
  ],
};
const invocation: TraceTreeSpan = {
  ...root,
  id: spanKey("3"),
  parent_id: root.id,
  correlation_id: hash("c"),
  kind: "tool",
  name: "delegate_agent",
  status: "error",
  duration_ms: 7,
};
const model: TraceTreeSpan = {
  ...root,
  id: spanKey("4"),
  parent_id: specialist.id,
  correlation_id: hash("e"),
  kind: "model",
  name: "scripted",
  status: "ok",
  duration_ms: 4.5,
  billing: {
    status: "unknown",
    cost_nanos: "9007199254740993",
    accounted_tokens: 16,
  },
};
function LocaleSwitch() {
  const { locale, setLocale, t } = useI18n();
  return (
    <button
      type="button"
      onClick={() => {
        setLocale(locale === "en" ? "zh" : "en");
      }}
    >
      {t("language")}
    </button>
  );
}

it("arranges unordered spans by parent, follows delegation links and keeps the full per-call charge", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn(() =>
    Promise.resolve(
      Response.json({ spans: [model, invocation, specialist, root] }),
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  render(
    <I18nProvider>
      <LocaleSwitch />
      <TraceTreeView conversationId="run #1" />
    </I18nProvider>,
  );
  const region = within(
    screen.getByRole("region", { name: "Execution trace tree" }),
  );
  const charge = await region.findByText("Estimated $9,007,199.254740993");
  expect(charge).toBeVisible();
  expect(region.getByText("Redacted")).toBeVisible();
  expect(region.getByText("4.5 ms")).toBeVisible();
  const toggle = region.getByRole("button", {
    name: "Toggle children of catalog-analyst",
  });
  await user.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(charge).not.toBeInTheDocument();
  const details = within(
    region.getByRole("complementary", { name: "Span details" }),
  );
  expect(details.getByText(specialist.correlation_id)).toBeVisible();
  expect(details.getByText(/Tool started · search_files/)).toBeVisible();
  await user.click(details.getByRole("button", { name: /delegate_agent/ }));
  expect(details.getByText(invocation.correlation_id)).toBeVisible();
  await user.click(toggle);
  await user.click(region.getByRole("button", { name: /Model scripted/ }));
  expect(details.getByText("16 accounted tokens")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Language" }));
  expect(screen.getByRole("heading", { name: "执行追踪树" })).toBeVisible();
  expect(screen.getByText("已脱敏")).toBeVisible();
  expect(screen.getByText("计费口径 16 个 token")).toBeVisible();
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(fetcher).toHaveBeenCalledWith(
    "/api/harness/trace-tree/run%20%231",
    expect.objectContaining({ method: "GET" }),
  );
});

const crossDataset: PolicyPreview = {
  before_decision: { allowed: false, reason: "flow_arguments" },
  decision: { allowed: false, reason: "flow_tool" },
  before: {
    tools: ["search_files", "quarantine_files"],
    origins: ["input"],
    argument_rules: 3,
    targets: 1,
  },
  after: {
    tools: ["search_files"],
    origins: ["input"],
    argument_rules: 1,
    targets: 0,
  },
};
const policyPath = "/api/harness/flow-policy/preview";
const routingPath = "/api/harness/routing/calibrate-preview";
const identity = {
  actor: "reviewer",
  zero_users: false,
  effective_scopes: { scopes: [] },
};
const routing: RoutingPreview = {
  endpoints: [0.1, 0.6, 0.9],
  rates: [0, 0.5, 1],
  metrics: {
    samples: 8,
    abstention_rate: 0.25,
    joint_accepted_error_rate: 0.125,
    brier_score: 0.1875,
    ece: 0.25,
    expected_cost: "0.004",
    always_strong_cost: "0.008",
  },
};

it("submits a scoped cross-dataset example and compares the two policy decisions", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn<
    (path: string, init: { method: string; body?: string }) => Promise<Response>
  >((path) =>
    Promise.resolve(
      Response.json(path === policyPath ? crossDataset : identity),
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  render(
    <I18nProvider>
      <LocaleSwitch />
      <GovernanceLabPanel />
    </I18nProvider>,
  );
  expect(
    fetcher.mock.calls.filter(([path]) => path === policyPath),
  ).toHaveLength(0);
  await user.click(
    await screen.findByRole("button", { name: "Preview cross-dataset write" }),
  );
  const before = within(
    await screen.findByRole("region", { name: "Current policy" }),
  );
  expect(before.getByText("Blocked")).toBeVisible();
  expect(before.getByText("flow_arguments")).toBeVisible();
  const after = within(
    screen.getByRole("region", { name: "After intersection" }),
  );
  expect(after.getByText("flow_tool")).toBeVisible();
  expect(after.getByText("search_files")).toBeVisible();
  expect(after.queryByText("quarantine_files")).not.toBeInTheDocument();
  const request = fetcher.mock.calls.find(([path]) => path === policyPath)?.[1];
  expect(request?.method).toBe("POST");
  expect(JSON.parse(request?.body ?? "null")).toMatchObject({
    snapshot: { actor: "reviewer", dataset_id: "sample-a" },
    call: {
      name: "quarantine_files",
      arguments: { selection: { dataset_id: "sample-b" } },
    },
    proposal: { capabilities: [{ tool: "search_files" }] },
  });
  await user.click(screen.getByRole("button", { name: "Language" }));
  expect(
    within(screen.getByRole("region", { name: "取交集后" })).getByText(
      "已拦截",
    ),
  ).toBeVisible();
  expect(
    fetcher.mock.calls.filter(([path]) => path === policyPath),
  ).toHaveLength(1);
});

it("runs calibration with edited prices and preserves the held-out results when switching language", async () => {
  const user = userEvent.setup();
  const fetcher = vi.fn<
    (path: string, init: { method: string; body?: string }) => Promise<Response>
  >((path) =>
    Promise.resolve(Response.json(path === routingPath ? routing : identity)),
  );
  vi.stubGlobal("fetch", fetcher);
  render(
    <I18nProvider>
      <LocaleSwitch />
      <GovernanceLabPanel />
    </I18nProvider>,
  );
  const price = screen.getByRole("spinbutton", { name: "Cheap tier (USD)" });
  await user.clear(price);
  await user.type(price, "0.002");
  await user.click(screen.getByRole("button", { name: "Run calibration" }));
  const table = within(
    await screen.findByRole("table", { name: "Isotonic calibration table" }),
  );
  expect(table.getByRole("row", { name: "0.6 50%" })).toBeVisible();
  expect(
    screen.getByText("P(error and accepted)").nextElementSibling,
  ).toHaveTextContent("12.5%");
  expect(
    screen.getByText("Abstention rate").nextElementSibling,
  ).toHaveTextContent("25%");
  expect(
    screen.getByText("The cascade costs 50% less on this replay."),
  ).toBeVisible();
  const request = fetcher.mock.calls.find(
    ([path]) => path === routingPath,
  )?.[1];
  expect(request?.method).toBe("POST");
  expect(JSON.parse(request?.body ?? "null")).toMatchObject({
    cheap_cost: 0.002,
    alpha: 0.2,
  });
  await user.click(screen.getByRole("button", { name: "Language" }));
  expect(screen.getByRole("table", { name: "保序校准表" })).toBeVisible();
  expect(screen.getByText("弃权率").nextElementSibling).toHaveTextContent(
    "25%",
  );
  expect(
    fetcher.mock.calls.filter(([path]) => path === routingPath),
  ).toHaveLength(1);
});
