import { useI18n } from "../../i18n/useI18n";

import type { Quality as QualityData } from "../../api/types";

import "./quality-polish.css";

export function QualityScore({
  quality,
  small = false,
}: {
  quality: QualityData | null;
  small?: boolean;
}) {
  const { t } = useI18n();
  const total = quality?.total ?? 0;
  const bounded = Math.max(0, Math.min(100, total));
  return (
    <div
      className={`quality-score-gauge${small ? " quality-score-small" : ""}`}
      data-grade={quality?.grade}
    >
      {quality ? (
        <meter
          className="quality-native-meter"
          min={0}
          max={100}
          value={bounded}
          aria-label={t("qualityScore")}
          aria-valuetext={`${total.toFixed(1)} ${t("outOf100")}`}
        />
      ) : (
        <span className="sr-only">{t("scoreNotMeasured")}</span>
      )}
      <svg viewBox="0 0 120 120" aria-hidden="true">
        <circle className="quality-gauge-track" cx="60" cy="60" r="52" />
        {quality && bounded > 0 && (
          <circle
            className="quality-gauge-value"
            cx="60"
            cy="60"
            r="52"
            pathLength={100}
            strokeDasharray={`${String(bounded)} 100`}
            transform="rotate(-90 60 60)"
          />
        )}
      </svg>
      <div>
        <strong>{quality ? total.toFixed(1) : "—"}</strong>
        <span>{t("outOf100")}</span>
      </div>
    </div>
  );
}
