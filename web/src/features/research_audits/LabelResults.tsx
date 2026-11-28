import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { AuditTable } from "./AuditTable";

import type { PredictionRankingReport } from "./labelSchemas";

const reasons = {
  missing_target: "auditMissingTarget",
  missing_prediction: "auditMissingPrediction",
  stale_revision: "auditStale",
  target_mismatch: "auditMismatchTarget",
  in_sample: "auditInSample",
  unknown_provenance: "auditUnknownProvenance",
  missing_fold: "auditMissingFold",
  training_group_mismatch: "auditTrainingGroup",
  mixed_predictors: "auditMixed",
  missing_class: "auditMissingClass",
  small_class: "auditSmall",
  overlapping_thresholds: "auditOverlapping",
  multiclass: "auditMulticlass",
  global_predictor: "auditGlobalPredictor",
  insufficient_folds: "auditFolds",
  shared_group_predictor: "auditShared",
} as const;

const modes = {
  insufficient_evidence: "auditInsufficient",
  group_oof: "auditGroupOOF",
  global_heuristic: "auditGlobal",
} as const;

export function LabelResults({ report }: { report: PredictionRankingReport }) {
  const { t, locale } = useI18n();
  const number = new Intl.NumberFormat(locale, { maximumSignificantDigits: 6 });
  const formatMean = (mean: number | null) =>
    mean === null ? "—" : number.format(mean);
  return (
    <>
      <AuditTable
        title={t("auditRanked")}
        columns={[
          t("auditSample"),
          t("auditGroup"),
          t("auditObserved"),
          t("auditSelf"),
          t("auditMargin"),
          t("auditSuspicion"),
          t("auditConflict"),
        ]}
        rows={report.ranked}
        cells={({
          row,
          self_confidence,
          normalized_margin,
          suspicion,
          threshold_conflict,
          provenance_issue,
        }) => [
          row.sample_id,
          row.group,
          row.observed_label,
          number.format(self_confidence),
          number.format(normalized_margin),
          number.format(suspicion),
          provenance_issue
            ? t(reasons[provenance_issue])
            : threshold_conflict === null
              ? "—"
              : t(threshold_conflict ? "yes" : "no"),
        ]}
      />
      <AuditTable
        title={t("auditGroups")}
        columns={[
          t("auditGroup"),
          t("auditEvidence"),
          t("auditNegativeCount"),
          t("auditPositiveCount"),
          t("auditNegative"),
          t("auditPositive"),
          t("auditReasons"),
        ]}
        rows={report.groups}
        cells={(g) => [
          g.group,
          <Badge
            key="mode"
            tone={g.mode === "insufficient_evidence" ? "warn" : "neutral"}
          >
            {t(modes[g.mode])}
          </Badge>,
          g.negative_count,
          g.positive_count,
          formatMean(g.negative_threshold),
          formatMean(g.positive_threshold),
          g.reasons.map((r) => t(reasons[r])).join(" · ") || "—",
        ]}
      />
      {report.excluded.length > 0 && (
        <AuditTable
          title={t("auditUnscored")}
          columns={[t("auditSample"), t("auditReasons")]}
          rows={report.excluded}
          cells={(entry) => [entry.row.sample_id, t(reasons[entry.reason])]}
        />
      )}
      {report.missing_prediction_ids.length > 0 && (
        <AuditTable
          title={t("auditMissing")}
          columns={[t("auditSample")]}
          rows={report.missing_prediction_ids}
          cells={(sampleId) => [sampleId]}
        />
      )}
    </>
  );
}
