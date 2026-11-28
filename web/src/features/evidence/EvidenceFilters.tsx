import { Button, Input, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { EvidenceFilterPills } from "./EvidenceFilterPills";
import { filterFields } from "./filterOptions";
import { exampleFilters, initialFilters } from "./query";

import type { EvidenceFilters as Filters } from "./query";
import type { ReactNode } from "react";

export function EvidenceFilters({
  value,
  onChange,
  children,
}: {
  value: Filters;
  onChange: (value: Filters) => void;
  children?: ReactNode;
}) {
  const { t } = useI18n();
  return (
    <section className="evidence-filter-card" aria-label={t("evFilters")}>
      <div className="evidence-filter-toolbar">
        <div className="evidence-filter-actions">
          <Button
            variant="link"
            onClick={() => {
              onChange(exampleFilters);
            }}
          >
            {t("evExample")}
          </Button>
          <Button
            variant="link"
            onClick={() => {
              onChange(initialFilters);
            }}
          >
            {t("evReset")}
          </Button>
        </div>
        <label className="evidence-sort">
          {t("evSort")}
          <Select
            value={value.sort}
            onBlur={(event) => {
              if (value.sort !== event.target.value)
                onChange({
                  ...value,
                  sort: event.target.value as Filters["sort"],
                });
            }}
            onChange={(event) => {
              onChange({
                ...value,
                sort: event.target.value as Filters["sort"],
              });
            }}
          >
            <option value="review">{t("evSortReview")}</option>
            <option value="filename">{t("evSortFilename")}</option>
            <option value="quality">{t("evSortQuality")}</option>
          </Select>
        </label>
      </div>
      <details className="evidence-filter-panel">
        <summary>{t("evFilters")}</summary>
        <div className="evidence-filters">
          {filterFields.map((field) => (
            <label key={field.key}>
              <span>{t(field.label)}</span>
              <Select
                value={value[field.key]}
                onBlur={(event) => {
                  if (value[field.key] !== event.target.value)
                    onChange({ ...value, [field.key]: event.target.value });
                }}
                onChange={(event) => {
                  onChange({ ...value, [field.key]: event.target.value });
                }}
              >
                {field.options.map(([id, label]) => (
                  <option key={id} value={id}>
                    {t(label)}
                  </option>
                ))}
                {!field.options.some(([id]) => id === value[field.key]) && (
                  <option value={value[field.key]}>{value[field.key]}</option>
                )}
              </Select>
            </label>
          ))}
          {(
            [
              ["qualityMin", "evQualityMin"],
              ["qualityMax", "evQualityMax"],
            ] as const
          ).map(([key, label]) => (
            <label key={key}>
              <span>{t(label)}</span>
              <Input
                type="number"
                min={0}
                max={100}
                value={value[key]}
                onChange={(event) => {
                  onChange({
                    ...value,
                    [key]: Math.min(
                      100,
                      Math.max(0, Number(event.target.value)),
                    ),
                  });
                }}
              />
            </label>
          ))}
        </div>
      </details>
      <EvidenceFilterPills value={value} onChange={onChange} />
      {children}
    </section>
  );
}
