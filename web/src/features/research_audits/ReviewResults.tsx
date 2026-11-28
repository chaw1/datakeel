import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { AuditTable } from "./AuditTable";

import type { ReviewBatchesResult } from "./reviewSchemas";

const statuses = {
  redundant: "auditRedundant",
  complementary: "auditComplementary",
  mismatch: "auditMismatch",
  unresolved: "auditUnresolved",
} as const;
const bases = {
  identical_pixels_and_caption: "auditIdentical",
  empty_caption: "auditEmptyCaption",
  no_witness: "auditNoWitness",
  human: "auditHuman",
  replay: "auditReplayed",
} as const;

export function ReviewResults({ report }: { report: ReviewBatchesResult }) {
  const { t, locale } = useI18n();
  const { projection, complete_exclusion_components, caption_report } = report;
  const number = new Intl.NumberFormat(locale, { maximumSignificantDigits: 6 });
  return (
    <>
      <AuditTable
        title={t("auditBatches")}
        columns={[t("auditMembers"), t("auditObservedEdges"), t("auditPairs")]}
        rows={projection.batches}
        cells={(batch) => [
          batch.asset_ids.join(", "),
          batch.observed_edges.length,
          batch.pair_count,
        ]}
      />
      <AuditTable
        title={t("auditBridges")}
        columns={[
          t("auditSource"),
          t("auditTarget"),
          t("auditScore"),
          t("auditSizes"),
        ]}
        rows={projection.skipped_bridges}
        cells={({ edge, source_size, target_size }) => [
          edge.source_id,
          edge.target_id,
          number.format(edge.score),
          `${String(source_size)} + ${String(target_size)}`,
        ]}
      />
      <AuditTable
        title={t("auditComponents")}
        columns={[t("auditMembers")]}
        rows={complete_exclusion_components}
        cells={(group) => [group.join(", ")]}
      />
      {caption_report ? (
        <>
          <AuditTable
            title={t("auditCaptions")}
            columns={[
              t("auditSample"),
              t("auditCaption"),
              t("auditEvidence"),
              t("auditKeptWitness"),
              t("auditBasis"),
            ]}
            rows={caption_report.findings}
            cells={({ removed, status, retained_id, basis }) => [
              removed.asset_id,
              removed.caption || "—",
              <Badge
                key="status"
                tone={status === "redundant" ? "neutral" : "warn"}
              >
                {t(statuses[status])}
              </Badge>,
              retained_id ?? "—",
              t(bases[basis]),
            ]}
          />
          {caption_report.recommend_keep_ids.length > 0 && (
            <AuditTable
              title={t("auditRecommendKeep")}
              columns={[t("auditSample")]}
              rows={caption_report.recommend_keep_ids}
              cells={(id) => [id]}
            />
          )}
        </>
      ) : (
        <p>{t("auditNoCaptions")}</p>
      )}
    </>
  );
}
