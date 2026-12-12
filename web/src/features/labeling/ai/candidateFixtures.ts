import { draft, human, task } from "../../../test/taskAiFixtures";

import type {
  CandidateReplay,
  RevisionCandidates,
} from "../../../api/production";

type Pool = RevisionCandidates["pool"];
type Box = Pool["candidates"][number];
type Drop = Pool["suppressed"][number];

export const original: Pool["policy"] = {
  min_confidence: 0.5,
  min_box_area: 8,
  exclude_internal_edge: true,
  nms_iou_threshold: 0.5,
  containment_threshold: null,
  containment_max_area_ratio: 2.2,
};
const interior: Box = {
  candidate_id: "cand-00002",
  label: "cat",
  box: [390, 100, 430, 140],
  confidence: 0.65,
  tile_id: "tile-0-0",
  scale: "tile",
  touches_internal_edge: false,
  touches_outer_edge: false,
};
const whole: Box = {
  ...interior,
  candidate_id: "cand-00001",
  confidence: 0.72,
  tile_id: "whole",
  scale: "whole",
};
const seam: Box = {
  ...interior,
  candidate_id: "cand-00003",
  box: [480, 200, 511, 240],
  confidence: 0.92,
  touches_internal_edge: true,
};
export const edge: Box = {
  ...interior,
  candidate_id: "cand-00004",
  box: [810, 80, 880, 145],
  tile_id: "tile-0-1",
  confidence: null,
  touches_outer_edge: true,
};
const seamDrop: Drop = {
  candidate_id: seam.candidate_id,
  label: seam.label,
  reason: "internal_edge_truncated",
  detail: "tile=tile-0-0",
};
const duplicate: Drop = {
  candidate_id: whole.candidate_id,
  label: whole.label,
  reason: "nms_duplicate",
  retained_id: interior.candidate_id,
  detail: "IoU=1.000",
};
const low: Drop = {
  candidate_id: interior.candidate_id,
  label: interior.label,
  reason: "low_confidence",
  detail: "confidence=0.650",
};
const windowShape = {
  x: 0,
  y: 0,
  width: 512,
  height: 512,
  full_width: 880,
  full_height: 512,
};
export const source: RevisionCandidates = {
  task_id: "task-1",
  sample_id: "sample-1",
  revision_id: "draft",
  model_name: "local-vision",
  model_version: "1.0",
  pool: {
    schema_version: "1.0",
    digest: "a".repeat(64),
    policy: original,
    config: {
      tile_size: 512,
      overlap: 128,
      include_full_image: true,
      exclude_internal_edge_margin: 2,
      min_confidence: 0.5,
      min_box_area: 8,
      nms_iou_threshold: 0.5,
      containment_threshold: null,
      containment_max_area_ratio: 2.2,
      max_tiles: 36,
    },
    tiles: [
      { ...windowShape, tile_id: "whole", scale: "whole", width: 880 },
      { ...windowShape, tile_id: "tile-0-0", scale: "tile" },
      { ...windowShape, tile_id: "tile-0-1", scale: "tile", x: 368 },
    ],
    candidates: [whole, interior, seam, edge],
    kept_ids: [interior.candidate_id, edge.candidate_id],
    suppressed: [seamDrop, duplicate],
    counts: {
      raw_total: 4,
      kept: 2,
      low_confidence: 0,
      small_area: 0,
      internal_edge_truncated: 1,
      nms_duplicate: 1,
      containment_duplicate: 0,
    },
  },
};
export const changes = {
  min_confidence: 0.8,
  min_box_area: 12,
  nms_iou_threshold: 0.65,
  exclude_internal_edge: false,
};
const before: CandidateReplay["before"] = {
  counts: source.pool.counts,
  kept: [interior, edge],
  suppressed: source.pool.suppressed,
};
export const report: CandidateReplay = {
  source_digest: source.pool.digest,
  original_policy: original,
  policy: { ...original, ...changes },
  before,
  after: {
    kept: [seam, edge],
    suppressed: [
      { ...low, candidate_id: whole.candidate_id, detail: "confidence=0.720" },
      low,
    ],
    counts: {
      ...before.counts,
      low_confidence: 2,
      internal_edge_truncated: 0,
      nms_duplicate: 0,
    },
  },
  restored: [{ candidate: seam, suppression: seamDrop }],
  removed: [{ candidate: interior, suppression: low }],
};
export const checked: CandidateReplay = {
  ...report,
  policy: original,
  after: before,
  restored: [],
  removed: [],
};
export const available = {
  ...draft,
  candidate_pool_status: "available" as const,
};
const history = task([available, human]);
export const current = {
  ...history,
  sample: { ...history.sample, image_width: 880, image_height: 512 },
};
export const path = "/api/production/tasks/task-1/revisions/draft/candidates";
