import { translator } from "../../i18n/context";

import type { CopilotContextSummary } from "./pageContext";
import type { ExecutionMode } from "../../api/types";
import type { Route } from "../../app/routing";
import type { Locale } from "../../i18n/context";
import type { replanEn } from "../../i18n/replanEn";

export type QuickPromptItem = {
  id: string;
  label: string;
  prompt: string;
  mode: ExecutionMode;
};
type PromptId = {
  [K in keyof typeof replanEn]: K extends `${infer Id}Label` ? Id : never;
}[keyof typeof replanEn];
const prompts = {
  dataset: [
    ["quickDataset1", "agent"],
    ["quickDataset2", "plan"],
    ["quickDataset3", "agent"],
  ],
  quality: [
    ["quickQuality1", "agent"],
    ["quickQuality2", "plan"],
    ["quickQuality3", "auto"],
  ],
  evidence: [
    ["quickEvidence1", "agent"],
    ["quickEvidence2", "agent"],
    ["quickEvidence3", "plan"],
  ],
  kg: [
    ["quickKg1", "agent"],
    ["quickKg2", "agent"],
    ["quickKg3", "plan"],
  ],
  standards: [
    ["quickStandards1", "agent"],
    ["quickStandards2", "agent"],
    ["quickStandards3", "plan"],
  ],
  approvals: [
    ["quickApprovals1", "agent"],
    ["quickApprovals2", "agent"],
    ["quickApprovals3", "plan"],
  ],
  runs: [
    ["quickRuns1", "agent"],
    ["quickRuns2", "agent"],
    ["quickRuns3", "plan"],
  ],
  traces: [
    ["quickTraces1", "agent"],
    ["quickTraces2", "agent"],
    ["quickTraces3", "plan"],
  ],
  labeling: [
    ["quickLabeling1", "agent"],
    ["quickLabeling2", "agent"],
    ["quickLabeling3", "plan"],
  ],
  assets: [
    ["quickAssets1", "agent"],
    ["quickAssets2", "agent"],
    ["quickAssets3", "plan"],
  ],
  catalog: [
    ["quickCatalog1", "agent"],
    ["quickCatalog2", "agent"],
    ["quickCatalog3", "plan"],
  ],
  workflows: [
    ["quickWorkflows1", "agent"],
    ["quickWorkflows2", "agent"],
    ["quickWorkflows3", "plan"],
  ],
  workbench: [
    ["quickWorkbench1", "agent"],
    ["quickWorkbench2", "agent"],
    ["quickWorkbench3", "plan"],
  ],
} satisfies Record<string, [PromptId, ExecutionMode][]>;
const contexts: Record<string, keyof typeof prompts> = {
  datasets: "dataset",
  quality: "quality",
  "quality-rules": "quality",
  evidence: "evidence",
  kg: "kg",
  standards: "standards",
  approvals: "approvals",
  runs: "runs",
  traces: "traces",
  labeling: "labeling",
  "data-assets": "assets",
  catalog: "catalog",
  workflows: "workflows",
  ontology: "catalog",
  ask: "catalog",
  lineage: "dataset",
  agent: "workbench",
  memory: "workbench",
  "custom-operators": "workflows",
  workbench: "workbench",
  dataset: "dataset",
  version: "dataset",
  file: "dataset",
  action_run: "runs",
  table: "catalog",
  column: "catalog",
  metric: "catalog",
  term: "catalog",
};

/** Three localized requests scoped to the current page or object; execution remains controlled. */
export function getQuickPrompts(
  route: Route,
  summary: CopilotContextSummary,
  locale: Locale,
): QuickPromptItem[] {
  const t = translator(locale);
  const kind =
    route.page === "object" ? (route.object?.kind ?? "workbench") : route.page;
  const group = contexts[kind] ?? "workbench";
  const dataset =
    route.object?.kind === "dataset" ? route.object.id : summary.datasetId;
  return prompts[group].map(([id, mode]) => ({
    id,
    mode,
    label: t(`${id}Label`),
    prompt: t(`${id}Prompt`, {
      dataset: dataset || (locale === "zh" ? "当前选择" : "current selection"),
      object:
        route.object?.id ??
        (locale === "zh" ? "当前选择" : "current selection"),
    }),
  }));
}
