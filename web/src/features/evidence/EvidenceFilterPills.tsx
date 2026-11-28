import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { initialFilters } from "./query";

import type { EvidenceFilters } from "./query";
import type { MessageKey } from "../../i18n/en";

const fields: [keyof EvidenceFilters, MessageKey][] = [
  ["concept", "evConcept"],
  ["scene", "evScene"],
  ["gap", "evGap"],
  ["split", "evSplit"],
  ["near", "evNear"],
  ["qualityMin", "evQualityMin"],
  ["qualityMax", "evQualityMax"],
];
const valueLabels: Record<string, MessageKey> = {
  person: "evPerson",
  car: "evCar",
  night: "evNight",
  rain: "evRain",
  indoor: "evIndoor",
  missing: "evMissingLabel",
  present: "evPresent",
  absent: "evAbsent",
  unknown: "evUnknown",
  train: "evTrain",
  val: "evVal",
  test: "evTest",
};

export function EvidenceFilterPills({
  value,
  onChange,
}: {
  value: EvidenceFilters;
  onChange: (value: EvidenceFilters) => void;
}) {
  const { t } = useI18n();
  const active = fields.filter(([key]) => value[key] !== initialFilters[key]);
  const presets = [
    ["polishAllEvidence", initialFilters],
    ["polishUnknownGaps", { ...initialFilters, gap: "unknown" }],
    ["polishLeakagePreset", { ...initialFilters, split: "val", near: "train" }],
  ] as const;
  return (
    <div className="evidence-filter-pills">
      <div className="evidence-presets">
        {presets.map(([key, filters]) => (
          <Button
            key={key}
            aria-pressed={
              fields.every(([field]) => value[field] === filters[field]) &&
              value.presence === filters.presence &&
              value.sceneState === filters.sceneState
            }
            onClick={() => {
              onChange({ ...filters, sort: value.sort });
            }}
          >
            {t(key)}
          </Button>
        ))}
      </div>
      <div
        className="evidence-active-filters"
        aria-label={t("polishActiveFilters")}
      >
        {!active.length && <span>{t("polishNoFilters")}</span>}
        {active.map(([key, label]) => {
          const raw = String(value[key]);
          const state =
            key === "concept"
              ? value.presence
              : key === "scene"
                ? value.sceneState
                : "";
          return (
            <Button
              key={key}
              variant="ghost"
              aria-label={t("evRemoveFilter", { condition: t(label) })}
              onClick={() => {
                onChange({ ...value, [key]: initialFilters[key] });
              }}
            >
              {t(label)}: {raw in valueLabels ? t(valueLabels[raw]) : raw}
              {state ? ` · ${t(valueLabels[state])}` : ""}
              <span aria-hidden="true">×</span>
            </Button>
          );
        })}
      </div>
    </div>
  );
}
