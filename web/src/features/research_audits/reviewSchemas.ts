// Response types generated from the research audit OpenAPI schemas.
export type ReviewBatchesResult = {
  projection: ReviewBatchProjection;
  complete_exclusion_components: string[][];
  caption_report: RetainedCaptionReport | null;
};

type ReviewBatchProjection = {
  max_cluster_size: number;
  batches: ReviewBatch[];
  skipped_bridges: SkippedBridgeEdge[];
  readonly review_pair_count: number;
};

type RetainedCaptionReport = {
  findings: CaptionFinding[];
  readonly recommend_keep_ids: string[];
};

type ReviewBatch = {
  asset_ids: string[];
  observed_edges: SimilarityEdge[];
  readonly pair_count: number;
};

type SkippedBridgeEdge = {
  edge: SimilarityEdge;
  source_size: number;
  target_size: number;
};

type CaptionFinding = {
  removed: CaptionRecord;
  status: CaptionStatus;
  retained_id: string | null;
  basis: CaptionBasis;
};

type SimilarityEdge = {
  source_id: string;
  target_id: string;
  kind: EdgeKind;
  score: number;
};

type CaptionRecord = {
  asset_id: string;
  caption: string;
  pixel_sha256?: string | null;
};

type CaptionStatus = "redundant" | "complementary" | "mismatch" | "unresolved";

type CaptionBasis =
  | VerdictSource
  | ("identical_pixels_and_caption" | "empty_caption" | "no_witness");

type EdgeKind = "exact" | "dhash" | "text" | "caption";

type VerdictSource = "human" | "replay";
