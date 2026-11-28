import { useState } from "react";

import { Badge, EmptyState } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { readObjectTarget } from "../object/navigation";

import { qualityDimensions, qualityGrade } from "./labels";
import { QualityDimensions } from "./QualityDimensions";
import { QualityFindings } from "./QualityFindings";
import { QualityScore } from "./QualityScore";

import type { FileItem, Quality as QualityData } from "../../api/types";

import "./quality-polish.css";

export default function Quality({
  quality,
  compact = false,
  datasetId,
  files = [],
}: {
  quality: QualityData | null;
  compact?: boolean;
  datasetId?: string;
  files?: FileItem[];
}) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState("");
  const source = readObjectTarget(window.location.hash);
  const sourceDatasetId =
    datasetId ?? (source?.kind === "dataset" ? source.id : undefined);
  if (!quality)
    return (
      <EmptyState
        icon="quality"
        title={t("qualityIsOnItsWay")}
        description={t("scoresAndIssuesAppearAfterTheDatasetIsAnalyzed")}
      />
    );
  const active = chosen in quality.dimensions ? chosen : "";
  const weakest = Object.entries(quality.dimensions)
    .filter(([, value]) => value.included)
    .sort(([, a], [, b]) => a.score - b.score)
    .at(0);
  return (
    <div
      className={`quality-content quality-polish${compact ? " compact-quality" : ""}`}
    >
      <div className="quality-summary">
        <QualityScore quality={quality} />
        <div>
          <Badge
            tone={
              quality.grade === "poor" || quality.grade === "fair"
                ? "warn"
                : "ok"
            }
          >
            {qualityGrade(quality.grade, t)}
          </Badge>
          <h3>{t("fiveDimensionsOneWeightedScore")}</h3>
          <p>
            {t("polishQualityCoverage", { count: quality.file_count })} ·{" "}
            {t("polishFindingsCount", { count: quality.issues.length })}
          </p>
          {!compact && weakest && (
            <button
              className="text-button quality-weakest"
              onClick={() => {
                setChosen(weakest[0]);
              }}
            >
              {t("polishLowestDimension", {
                dimension:
                  weakest[0] in qualityDimensions
                    ? t(qualityDimensions[weakest[0]])
                    : weakest[0],
              })}
              <span aria-hidden="true">↓</span>
            </button>
          )}
        </div>
      </div>
      {!compact && (
        <p className="quality-dimension-hint">{t("polishDimensionHint")}</p>
      )}
      <QualityDimensions
        quality={quality}
        compact={compact}
        active={active}
        onChoose={setChosen}
      />
      {!compact && (
        <QualityFindings
          quality={quality}
          active={active}
          datasetId={sourceDatasetId}
          files={files}
          onReset={() => {
            setChosen("");
          }}
        />
      )}
    </div>
  );
}
