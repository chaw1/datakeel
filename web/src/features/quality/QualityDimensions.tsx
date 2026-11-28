import { useI18n } from "../../i18n/useI18n";

import { qualityDimensions } from "./labels";

import type { Quality } from "../../api/types";

export function QualityDimensions({
  quality,
  compact,
  active,
  onChoose,
}: {
  quality: Quality;
  compact: boolean;
  active: string;
  onChoose: (dimension: string) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="quality-dimensions">
      {Object.entries(quality.dimensions).map(([key, detail], index) => {
        const label =
          key in qualityDimensions
            ? t(qualityDimensions[key])
            : key.replaceAll("_", " ");
        const score = Math.max(0, Math.min(100, detail.score));
        const warning =
          detail.included &&
          detail.score <
            ("warning" in quality.config.thresholds
              ? quality.config.thresholds.warning
              : 60);
        return (
          <article
            className={`quality-dimension${active === key ? " is-selected" : ""}${!detail.included ? " is-excluded" : ""}`}
            data-warning={warning}
            key={key}
          >
            <div className="quality-dimension-heading">
              <span className="quality-dimension-number" aria-hidden="true">
                {String(index + 1).padStart(2, "0")}
              </span>
              {compact ? (
                <span>{label}</span>
              ) : (
                <button
                  className="text-button"
                  aria-pressed={active === key}
                  onClick={() => {
                    onChoose(active === key ? "" : key);
                  }}
                >
                  {label}
                </button>
              )}
              <strong>
                {detail.included ? detail.score.toFixed(1) : t("nA")}
              </strong>
            </div>
            {detail.included ? (
              <div
                className="quality-dimension-meter"
                aria-label={t("polishDimensionScore", { dimension: label })}
              >
                <meter
                  className="quality-native-meter"
                  min={0}
                  max={100}
                  value={score}
                  aria-label={t("polishDimensionScore", { dimension: label })}
                />
                <svg
                  viewBox="0 0 100 4"
                  preserveAspectRatio="none"
                  aria-hidden="true"
                >
                  <path className="quality-meter-track" d="M0 2H100" />
                  <path
                    className="quality-meter-value"
                    d="M0 2H100"
                    pathLength={100}
                    strokeDasharray={`${String(score)} 100`}
                  />
                </svg>
              </div>
            ) : (
              <div className="quality-excluded-rule" />
            )}
            {!compact && (
              <p>
                {detail.included
                  ? t("weightedScore", { weight: detail.weight.toFixed(1) })
                  : t("noAnnotationEvidenceRemainingWeightsAreNormalized")}
              </p>
            )}
          </article>
        );
      })}
    </div>
  );
}
