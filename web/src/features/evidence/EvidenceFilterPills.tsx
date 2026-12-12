import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { filterOptionLabel } from "./filterOptions";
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
      {active.length > 0 && (
        <div
          className="evidence-active-filters"
          aria-label={t("polishActiveFilters")}
        >
          {active.map(([key, label]) => {
            const raw = String(value[key]);
            const labelKey = filterOptionLabel(key, raw);
            const state =
              key === "concept"
                ? filterOptionLabel("presence", value.presence)
                : key === "scene"
                  ? filterOptionLabel("sceneState", value.sceneState)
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
                <span
                  className="evidence-pill-label"
                  title={labelKey ? undefined : raw}
                >
                  {t(label)}: {labelKey ? t(labelKey) : raw}
                  {state ? ` · ${t(state)}` : ""}
                </span>
                <span aria-hidden="true">×</span>
              </Button>
            );
          })}
        </div>
      )}
    </div>
  );
}
