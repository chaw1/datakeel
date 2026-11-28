import { useState } from "react";

import { lineageHref } from "../../app/lineageNavigation";
import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { CaptionEvidence } from "./CaptionEvidence";
import { anchors, concepts } from "./matrix";
import { SamplePreview } from "./SamplePreview";

import type { EvidenceSample } from "../../api/types";
import type { LineageTarget } from "../../app/navigation";

export function EvidenceInspector({
  sample,
  activeConcept,
  onHover,
  onOpenGraph,
}: {
  sample: EvidenceSample;
  activeConcept: string;
  onHover: (id: string) => void;
  onOpenGraph: (target: LineageTarget) => void;
}) {
  const { t } = useI18n();
  const [zoom, setZoom] = useState(100);
  const [overlays, setOverlays] = useState(true);
  const target: LineageTarget = {
    datasetId: sample.dataset_id,
    assetId: sample.asset_ref.asset_id,
    includeSemantic: true,
  };
  return (
    <section className="evidence-inspector" aria-label={t("polishImage")}>
      <div className="evidence-image-toolbar">
        <div className="evidence-image-modes">
          {([true, false] as const).map((shown) => (
            <Button
              key={String(shown)}
              aria-pressed={overlays === shown}
              onClick={() => {
                setOverlays(shown);
              }}
            >
              {t(shown ? "polishAnnotated" : "polishOriginal")}
            </Button>
          ))}
        </div>
        <div className="evidence-zoom-controls">
          <Button
            aria-label={t("polishZoomOut")}
            disabled={!sample.thumbnail_url || zoom <= 100}
            onClick={() => {
              setZoom((value) => Math.max(100, value - 50));
            }}
          >
            −
          </Button>
          <Button
            aria-label={t("polishZoomReset")}
            disabled={!sample.thumbnail_url}
            onClick={() => {
              setZoom(100);
            }}
          >
            {zoom}%
          </Button>
          <Button
            aria-label={t("polishZoomIn")}
            disabled={!sample.thumbnail_url || zoom >= 300}
            onClick={() => {
              setZoom((value) => Math.min(300, value + 50));
            }}
          >
            +
          </Button>
        </div>
      </div>
      <div
        className="evidence-image-viewport"
        role="region"
        aria-label={t("polishZoomHint")}
      >
        <div
          className="evidence-zoom-canvas"
          style={{ width: `${String(zoom)}%` }}
        >
          <SamplePreview
            sample={sample}
            boxes={overlays ? sample.annotation_boxes : []}
            activeId={activeConcept}
            numbers={concepts(sample)}
          />
        </div>
      </div>
      <p className="evidence-zoom-hint">{t("polishZoomHint")}</p>
      <div className="evidence-inspector-caption">
        <span className="eyebrow">{t("evCaption")}</span>
        <CaptionEvidence
          caption={sample.caption}
          spans={sample.caption_spans}
          ranges={anchors(sample)}
          activeId={activeConcept}
          onActive={onHover}
        />
        <dl className="evidence-inspector-facts">
          <div>
            <dt>{t("evQuality")}</dt>
            <dd>{sample.quality_score.toFixed(1)}</dd>
          </div>
          <div>
            <dt>{t("evVersion")}</dt>
            <dd>
              <code>{sample.source_version}</code>
            </dd>
          </div>
        </dl>
        <a
          className="button ui-button"
          href={lineageHref(target)}
          onClick={(event) => {
            if (
              event.metaKey ||
              event.ctrlKey ||
              event.shiftKey ||
              event.altKey
            )
              return;
            event.preventDefault();
            onOpenGraph(target);
          }}
        >
          {t("evViewGraph")}
        </a>
      </div>
      {sample.near_duplicates.length > 0 && (
        <details className="evidence-detail-neighbors">
          <summary>
            {t("evNeighbors")} · {sample.near_duplicates.length}
          </summary>
          {sample.near_duplicates.map((candidate) => (
            <p key={candidate.assertion_id}>
              <code>{candidate.asset_ref.asset_id}</code>
              <br />
              {t("evDirectDistance", { distance: candidate.distance })} ·{" "}
              {candidate.reason}
            </p>
          ))}
        </details>
      )}
    </section>
  );
}
