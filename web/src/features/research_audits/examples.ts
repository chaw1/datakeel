const targets = [
  "intact",
  "intact",
  "intact",
  "cracked",
  "cracked",
  "cracked",
].map((observed_label, i) => ({
  sample_id: `tray-0${String(i + 1)}`,
  content_revision: String(i + 1).repeat(64),
  group: "kiln-a",
  observed_label,
}));

export const labelExample = {
  artifact: {
    schema_version: "1",
    class_order: ["intact", "cracked"],
    predictor_scope: "group_specific",
    rows: targets.map((row, i) => ({
      ...row,
      p1: [0.05, 0.12, 0.94, 0.86, 0.9, 0.96][i],
      predictor_digest: "a".repeat(64),
      provenance: "out_of_fold",
      fold_id: `fold-${String(i % 2)}`,
      training_group: row.group,
    })),
  },
  snapshot: { samples: targets },
  policy: { metric: "self_confidence", min_per_class: 3 },
};

const retained = {
  asset_id: "frame-a",
  caption: "A heron standing in shallow water.",
  pixel_sha256: "b".repeat(64),
};

export const reviewExample = {
  edges: [
    { source_id: "frame-a", target_id: "frame-b", kind: "exact", score: 1 },
    { source_id: "frame-c", target_id: "frame-d", kind: "dhash", score: 0.98 },
    { source_id: "frame-b", target_id: "frame-c", kind: "dhash", score: 0.91 },
  ],
  captions: {
    retained: [retained],
    removed: [
      { ...retained, asset_id: "frame-b" },
      { asset_id: "frame-c", caption: "The heron is holding a fish." },
    ],
  },
  max_cluster_size: 2,
};

const table = "lab/main/readings";
const definition = {
  id: "daily_readings",
  name: "Daily readings",
  description: "Aggregate the observed readings.",
  owner: "Lab",
  measure: { table, column: `${table}/value`, aggregation: "sum" },
  time: { column: `${table}/day` },
};

export const metricExample = {
  metric: { definition: { ...definition, version: 2 } },
  reference_metric: {
    definition: {
      ...definition,
      version: 1,
      measure: { ...definition.measure, aggregation: "max" },
    },
  },
  query: { dialect: "sqlite" },
  profile: {
    columns: [
      { name: "value", kind: "integer" },
      { name: "day", kind: "date" },
    ],
  },
  max_instances: 32,
};
