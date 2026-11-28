import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { I18nProvider } from "../../i18n/I18nProvider";

import { labelExample, metricExample, reviewExample } from "./examples";
import { ResearchAuditLab } from "./ResearchAuditLab";

const ranked = {
  schema_version: "1",
  class_order: ["intact", "cracked"],
  predictor_scope: "group_specific",
  policy: { metric: "normalized_margin", min_per_class: 3 },
  ranked: [
    {
      row: {
        ...labelExample.artifact.rows[0],
        sample_id: "test-tray",
        p1: 0.875,
      },
      self_confidence: 0.125,
      normalized_margin: 0.125,
      suspicion: 0.875,
      provenance_issue: null,
      threshold_conflict: null,
    },
  ],
  groups: [
    {
      group: "kiln-a",
      mode: "insufficient_evidence",
      reasons: ["small_class"],
      negative_count: 1,
      positive_count: 0,
      negative_threshold: 0.875,
      positive_threshold: null,
    },
  ],
  excluded: [],
  missing_prediction_ids: [],
};

const bridge = reviewExample.edges[2];
const batches = {
  projection: {
    max_cluster_size: 2,
    batches: [
      {
        asset_ids: ["frame-a", "frame-b"],
        pair_count: 1,
        observed_edges: [reviewExample.edges[0]],
      },
      { asset_ids: ["frame-c"], pair_count: 0, observed_edges: [] },
    ],
    review_pair_count: 1,
    skipped_bridges: [{ edge: bridge, source_size: 2, target_size: 1 }],
  },
  complete_exclusion_components: [["frame-a", "frame-b", "frame-c"]],
  caption_report: {
    findings: [
      {
        removed: {
          asset_id: "frame-c",
          caption: "A band on the gull's leg",
          pixel_sha256: null,
        },
        retained_id: null,
        basis: "no_witness",
        status: "unresolved",
      },
    ],
    recommend_keep_ids: ["frame-c"],
  },
};

const scope = { dialect: "sqlite", max_instances: 32, max_rows: 2 };
const agreement = {
  status: "NO_COUNTEREXAMPLE_WITHIN_BUDGET",
  scope,
  db_version: "3.46",
  instances: 12,
  minimization_instances: 0,
  coverage: ["row_count:2"],
  reason: null,
  witness: null,
  witness_json: null,
};

function mockResponse(result: unknown, status = 200) {
  const fetch = vi
    .fn<(path: string, init?: RequestInit) => Promise<Response>>()
    .mockResolvedValue(Response.json(result, { status }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function requestBody(init?: RequestInit): unknown {
  if (typeof init?.body !== "string")
    throw new Error("Expected a JSON request");
  return JSON.parse(init.body) as unknown;
}

const activePanel = () => within(screen.getByRole("tabpanel"));

async function loadAndRun(
  user: ReturnType<typeof userEvent.setup>,
  zh = false,
) {
  const panel = activePanel();
  const example = zh ? "加载样例" : "Load example";
  const run = zh ? "运行预览" : "Run preview";
  await user.click(panel.getByRole("button", { name: example }));
  await user.click(panel.getByRole("button", { name: run }));
}

it("loads versioned prediction rows, sends the selected ranking metric, and shows the response", async () => {
  const fetch = mockResponse(ranked);
  const user = userEvent.setup();
  render(<ResearchAuditLab />);
  expect(screen.getByRole("tab", { name: /DeCoLe/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await user.click(activePanel().getByRole("button", { name: "Load example" }));
  expect(fetch).not.toHaveBeenCalled();
  await user.selectOptions(
    activePanel().getByRole("combobox", { name: "Ranking metric" }),
    "normalized_margin",
  );
  await user.click(activePanel().getByRole("button", { name: "Run preview" }));
  expect(
    await activePanel().findByRole("cell", { name: "test-tray" }),
  ).toBeVisible();
  expect(activePanel().getByText("Insufficient evidence")).toBeVisible();
  expect(activePanel().getByText("Too few examples in a class")).toBeVisible();
  const [path, init] = fetch.mock.calls[0];
  expect(path).toBe("/api/audits/label-ranking/preview");
  expect(requestBody(init)).toHaveProperty(
    "artifact.rows.0.sample_id",
    "tray-01",
  );
  expect(init?.method).toBe("POST");
  expect(requestBody(init)).toMatchObject({
    artifact: {
      schema_version: "1",
    },
    policy: { metric: "normalized_margin" },
  });
});

it("switches to bounded reviews and exposes both the skipped bridge and its full component", async () => {
  const fetch = mockResponse(batches);
  const user = userEvent.setup();
  render(<ResearchAuditLab />);
  await user.click(screen.getByRole("tab", { name: /VL-Dedup/ }));
  await loadAndRun(user);
  expect(
    await activePanel().findByText("A band on the gull's leg"),
  ).toBeVisible();
  const bridgeTable = activePanel().getByRole("table", {
    name: "Skipped bridge edges",
  });
  expect(
    within(bridgeTable).getByRole("row", { name: /frame-b.*frame-c/ }),
  ).toBeVisible();
  expect(
    activePanel().getByRole("table", { name: "Full exclusion components" }),
  ).toHaveTextContent(/frame-a.*frame-b.*frame-c/);
  const [path, init] = fetch.mock.calls[0];
  expect(path).toBe("/api/audits/review-batches/preview");
  expect(requestBody(init)).toHaveProperty(
    "captions.retained.0.asset_id",
    "frame-a",
  );
  expect(requestBody(init)).toHaveProperty("max_cluster_size", 2);
});

it("renders the bounded verifier outcome and its real budget in Chinese", async () => {
  localStorage.setItem("datakeel.locale", "zh");
  const fetch = mockResponse(agreement);
  const user = userEvent.setup();
  render(
    <I18nProvider>
      <ResearchAuditLab />
    </I18nProvider>,
  );
  const sqlTab = screen.getByRole("tab", { name: /SQLWitness/ });
  await user.click(sqlTab);
  expect(sqlTab).toHaveAttribute("aria-selected", "true");
  await loadAndRun(user, true);
  expect(await activePanel().findByText("预算内未发现反例")).toBeVisible();
  expect(activePanel().getByText(/已检查 12 个实例，预算 32 个/)).toBeVisible();
  const [path, init] = fetch.mock.calls[0];
  expect(path).toBe("/api/audits/metric-verify/preview");
  expect(requestBody(init)).toMatchObject({
    metric: { definition: { measure: { aggregation: "sum" } } },
    reference_metric: { definition: { measure: { aggregation: "max" } } },
    max_instances: 32,
  });
});

it("keeps invalid JSON local and surfaces a failed preview without rendering a result", async () => {
  const missing = { loc: ["body", "artifact"], msg: "Field required" };
  const fetch = mockResponse({ detail: [missing] }, 422);
  const user = userEvent.setup();
  render(<ResearchAuditLab />);
  await user.click(activePanel().getByRole("button", { name: "Load example" }));
  const editor = activePanel().getByRole("textbox", { name: "Input JSON" });
  await user.clear(editor);
  await user.paste("{");
  await user.click(activePanel().getByRole("button", { name: "Run preview" }));
  expect(await activePanel().findByRole("alert")).toBeVisible();
  expect(fetch).not.toHaveBeenCalled();
  const raw =
    '{"policy":{"metric":"self_confidence"},"threshold":1.0,"id":9007199254740993}';
  await user.clear(editor);
  await user.paste(raw);
  await user.selectOptions(
    activePanel().getByRole("combobox"),
    "normalized_margin",
  );
  await user.click(activePanel().getByRole("button", { name: "Run preview" }));
  expect(await activePanel().findByRole("alert")).toHaveTextContent(
    "body.artifact Field required",
  );
  expect(fetch.mock.calls[0][1]?.body).toBe(
    raw.replace("self_confidence", "normalized_margin"),
  );
});

it("shows fixture rows and both outputs and preserves the full witness for replay", async () => {
  const witness = {
    request: {
      ...metricExample,
      profile: {
        columns: [
          { name: "value", kind: "real" },
          { name: "day", kind: "date" },
        ],
      },
    },
    scope,
    db_version: "3.46",
    fixture_digest: "d".repeat(64),
    difference: "revision",
    rows: [
      [1, "2024-03-31"],
      [1, "2024-03-31"],
    ],
    queries: ["SUM", "MAX"].map((aggregation, i) => ({
      metric_id: "daily_readings",
      metric_version: 2 - i,
      source_id: "lab",
      dialect: "sqlite",
      sql: `SELECT ${aggregation}("value") AS "value" FROM "main"."readings"`,
      parameters: {},
      tables: ["lab/main/readings"],
      columns: ["lab/main/readings/value"],
    })),
    actual: { columns: ["value"], rows: [[2]], truncated: false },
    expected: { columns: ["value"], rows: [[1]], truncated: false },
  };
  const witnessJson = JSON.stringify(witness).replaceAll(
    '[1,"2024-03-31"]',
    '[1.0,"2024-03-31"]',
  );
  mockResponse({
    ...agreement,
    status: "COUNTEREXAMPLE",
    witness,
    witness_json: witnessJson,
  });
  const user = userEvent.setup();
  render(<ResearchAuditLab />);
  await user.click(screen.getByRole("tab", { name: /SQLWitness/ }));
  await loadAndRun(user);
  const fixture = await activePanel().findByRole("table", {
    name: "Minimal fixture rows",
  });
  expect(
    within(fixture).getAllByRole("cell", { name: '"2024-03-31"' }),
  ).toHaveLength(2);
  const actual = activePanel().getByRole("table", { name: "SQL result" });
  expect(within(actual).getByRole("cell", { name: "2" })).toBeVisible();
  const expected = screen.getByRole("table", { name: "Reference result" });
  expect(within(expected).getByRole("cell", { name: "1" })).toBeVisible();
  await user.click(activePanel().getByText("Replayable witness (JSON)"));
  const download = activePanel().getByRole("link");
  expect(download).toHaveAttribute("download", "sql-witness.json");
  expect(download).toHaveAttribute(
    "href",
    `data:application/json;charset=utf-8,${encodeURIComponent(witnessJson)}`,
  );
});
