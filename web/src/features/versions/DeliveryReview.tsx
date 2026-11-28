import { useImperativeHandle, useRef, useState } from "react";

import { get } from "../../api/client";
import { EmptyState, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { DeliveryCandidate } from "./DeliveryCandidate";
import { SnapshotCard } from "./SnapshotCard";
import "./delivery-review.css";

import type { Pair } from "./review/diff";
import type { Version } from "../../api/types";
import type { Ref } from "react";

export function DeliveryReview({
  datasetId,
  versions,
  onChanged,
  ref,
}: {
  datasetId: string;
  versions: Version[];
  onChanged?: () => void;
  ref?: Ref<(pair: Pair) => void>;
}) {
  const { t } = useI18n();
  const [selection, setSelection] = useState("");
  const [baselineId, setBaselineId] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Version | null>(null);
  const [error, setError] = useState("");
  const ordered = [
    ...versions.filter((item) => item.id !== snapshot?.id),
    ...(snapshot ? [snapshot] : []),
  ].sort((a, b) => b.created_at - a.created_at || b.id.localeCompare(a.id));
  const candidateId = selection || ordered[0]?.id || "";
  const candidate = ordered.find((item) => item.id === candidateId);
  const baselines = ordered.filter((item) => item.id !== candidateId);
  const baseline = baselineId === null ? (baselines[0]?.id ?? "") : baselineId;
  const baselineVersion = baselines.find((item) => item.id === baseline);

  const heading = useRef<HTMLHeadingElement>(null);
  const revision = useRef(0);
  function select(id: string, baseline: string | null) {
    revision.current++;
    setSelection(id);
    setBaselineId(baseline);
    setError("");
  }
  useImperativeHandle(
    ref,
    () => (pair: Pair) => {
      select(pair.after, pair.before);
      heading.current?.focus();
    },
    [],
  );

  async function corrected(versionId: string) {
    const request = ++revision.current;
    setBaselineId(candidateId);
    setSelection(versionId);
    setError("");
    onChanged?.();
    try {
      const saved = await get<Version[]>(
        `/api/datasets/${encodeURIComponent(datasetId)}/versions`,
      );
      if (request !== revision.current) return;
      const created = saved.find((item) => item.id === versionId);
      if (!created) throw new Error(t("someDataIsNotAvailableYet"));
      setSnapshot(created);
    } catch (reason) {
      if (request !== revision.current) return;
      setError(reason instanceof Error ? reason.message : String(reason));
    }
  }

  return (
    <Surface
      as="section"
      className="delivery-review"
      aria-label={t("deliveryReview")}
    >
      <header className="delivery-header">
        <h3 ref={heading} tabIndex={-1}>
          {t("deliveryReview")}
        </h3>
        <p className="muted">{t("deliveryReviewIntro")}</p>
      </header>
      {ordered.length === 0 ? (
        <EmptyState title={t("trainingNoVersions")} />
      ) : (
        <div className="version-snapshot-pair">
          <SnapshotCard
            datasetId={datasetId}
            items={ordered}
            selectedId={candidateId}
            onSelect={(id) => {
              select(id, null);
            }}
          />
          <SnapshotCard
            datasetId={datasetId}
            items={baselines}
            selectedId={baselineVersion?.id ?? ""}
            baseline
            onSelect={setBaselineId}
          />
        </div>
      )}
      {!candidate && !!candidateId && !error && (
        <p role="status">{t("loadingData")}</p>
      )}
      {error && !candidate && (
        <p role="alert" className="error-banner">
          {error}
        </p>
      )}
      {candidate && (
        <DeliveryCandidate
          key={candidate.id}
          datasetId={datasetId}
          version={candidate}
          baseline={baselineVersion}
          corrected={candidate.id === snapshot?.id}
          onCorrected={(id) => void corrected(id)}
          onChanged={onChanged}
        />
      )}
    </Surface>
  );
}
