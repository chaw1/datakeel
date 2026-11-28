// Response types generated from the research audit OpenAPI schemas.
export type PredictionRankingReport = {
  schema_version: "1";
  class_order: string[];
  predictor_scope: "group_specific" | "global";
  policy: RankingPolicy;
  ranked: RankedPrediction[];
  excluded: ExcludedPrediction[];
  groups: GroupEvidence[];
  missing_prediction_ids: string[];
};

type RankingPolicy = {
  metric: "self_confidence" | "normalized_margin";
  min_per_class: number;
};

type RankedPrediction = {
  row: PredictionRow;
  self_confidence: number;
  normalized_margin: number;
  suspicion: number;
  provenance_issue:
    | (
        | "missing_target"
        | "missing_prediction"
        | "stale_revision"
        | "target_mismatch"
        | "in_sample"
        | "unknown_provenance"
        | "missing_fold"
        | "training_group_mismatch"
        | "mixed_predictors"
        | "missing_class"
        | "small_class"
        | "overlapping_thresholds"
        | "multiclass"
        | "global_predictor"
        | "insufficient_folds"
        | "shared_group_predictor"
      )
    | null;
  threshold_conflict: boolean | null;
};

type ExcludedPrediction = {
  row: PredictionRow;
  reason:
    | "missing_target"
    | "missing_prediction"
    | "stale_revision"
    | "target_mismatch"
    | "in_sample"
    | "unknown_provenance"
    | "missing_fold"
    | "training_group_mismatch"
    | "mixed_predictors"
    | "missing_class"
    | "small_class"
    | "overlapping_thresholds"
    | "multiclass"
    | "global_predictor"
    | "insufficient_folds"
    | "shared_group_predictor";
  current_target: PredictionTarget | null;
};

type GroupEvidence = {
  group: string;
  mode: "group_oof" | "global_heuristic" | "insufficient_evidence";
  reasons: (
    | "missing_target"
    | "missing_prediction"
    | "stale_revision"
    | "target_mismatch"
    | "in_sample"
    | "unknown_provenance"
    | "missing_fold"
    | "training_group_mismatch"
    | "mixed_predictors"
    | "missing_class"
    | "small_class"
    | "overlapping_thresholds"
    | "multiclass"
    | "global_predictor"
    | "insufficient_folds"
    | "shared_group_predictor"
  )[];
  negative_count: number;
  positive_count: number;
  negative_threshold: number | null;
  positive_threshold: number | null;
};

type PredictionRow = {
  sample_id: string;
  content_revision: string;
  group: string;
  observed_label: string;
  probabilities?: number[] | null;
  p1?: number | null;
  predictor_digest: string;
  fold_id?: string | null;
  provenance: "out_of_fold" | "in_sample" | "unknown";
  training_group?: string | null;
};

type PredictionTarget = {
  sample_id: string;
  content_revision: string;
  group: string;
  observed_label: string;
};
