import type {
  PolicyRequest,
  RoutingRequest,
  RoutingSample,
} from "./governanceInsightsApi";

export const dataset = "sample-a";
export const otherDataset = "sample-b";
export const queryTool = "search_files";
export const writeTool = "quarantine_files";

export function policyExample(
  actor: string,
  tool: string,
  target: string,
  tighten: boolean,
): PolicyRequest {
  const snapshot: PolicyRequest["snapshot"] = {
    task_id: "sample-inspection",
    dataset_id: dataset,
    actor,
    capabilities: [
      {
        tool: queryTool,
        origins: ["input"],
        arguments: [{ kind: "exact", path: ["dataset_id"], values: [dataset] }],
      },
      {
        tool: writeTool,
        origins: ["input"],
        arguments: [
          {
            kind: "exact",
            path: ["selection", "dataset_id"],
            values: [dataset],
          },
          { kind: "exact", path: ["selection", "limit"], values: [1] },
        ],
        targets: [{ id: "sample-file", revision: "a".repeat(64) }],
      },
    ],
  };
  const args =
    tool === queryTool
      ? { dataset_id: target }
      : { selection: { dataset_id: target, limit: 1 } };
  return {
    snapshot,
    call: { name: tool, arguments: args },
    origin: { trust: "input", allowed_sinks: [queryTool, writeTool] },
    ...(tighten && {
      proposal: {
        ...snapshot,
        capabilities: snapshot.capabilities.filter(
          (cap) => cap.tool === queryTool,
        ),
      },
    }),
  };
}

// Every row represents an independent, labeled family with four recorded draws per tier.
function sample(
  split: "fit" | "holdout",
  index: number,
  score: number,
  cheapVotes: number,
  strongVotes: number,
): RoutingSample {
  const truth = index % 2 ? "inspect" : "classify";
  const other = index % 2 ? "classify" : "inspect";
  const draws = (votes: number) =>
    Array.from({ length: 4 }, (_, i) => (i < votes ? truth : other));
  return {
    family: split + "-" + String(index + 1),
    truth,
    score,
    cheap_prediction: cheapVotes > 2 ? truth : other,
    strong_prediction: strongVotes > 2 ? truth : other,
    cheap_samples: draws(cheapVotes),
    strong_samples: draws(strongVotes),
  };
}
const calibration = [
  ...Array.from({ length: 12 }, (_, i) => sample("fit", i, 0.15, 4, 4)),
  ...Array.from({ length: 8 }, (_, i) =>
    sample("fit", i + 12, 0.55, i % 2 ? 2 : 3, 4),
  ),
  ...Array.from({ length: 4 }, (_, i) =>
    sample("fit", i + 20, 0.9, i % 2 ? 1 : 2, i % 2 ? 2 : 4),
  ),
];
const evaluation = [
  sample("holdout", 0, 0.1, 4, 4),
  sample("holdout", 1, 0.1, 4, 4),
  sample("holdout", 2, 0.2, 4, 4),
  sample("holdout", 3, 0.4, 0, 4),
  sample("holdout", 4, 0.5, 3, 4),
  sample("holdout", 5, 0.7, 2, 4),
  sample("holdout", 6, 0.8, 2, 4),
  sample("holdout", 7, 0.9, 1, 2),
];

export function routingExample(
  alpha: number,
  cheap_cost: number,
  strong_cost: number,
): RoutingRequest {
  return {
    vocabulary: ["inspect", "classify", "NONE"],
    calibration,
    evaluation,
    alpha,
    cheap_cost,
    strong_cost,
  };
}
