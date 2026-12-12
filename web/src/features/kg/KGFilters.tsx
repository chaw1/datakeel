import { Input, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { statusLabels } from "./labels";

import type { KGQuery } from "../../api/kg";

export function KGFilters({
  value,
  types,
  onChange,
}: {
  value: KGQuery;
  types: string[];
  onChange: (query: KGQuery) => void;
}) {
  const { t } = useI18n();
  return (
    <div className="kg-filters">
      <label>
        {t("kgName")}
        <Input
          type="search"
          value={value.name ?? ""}
          onChange={(event) => {
            onChange({ ...value, name: event.target.value || null });
          }}
        />
      </label>
      <label>
        {t("kgType")}
        <Select
          aria-label={t("kgType")}
          value={value.entity_type ?? ""}
          onChange={(event) => {
            onChange({ ...value, entity_type: event.target.value || null });
          }}
        >
          <option value="">{t("kgAllTypes")}</option>
          {types.map((type) => (
            <option key={type}>{type}</option>
          ))}
        </Select>
      </label>
      <label>
        {t("kgStatus")}
        <Select
          aria-label={t("kgStatus")}
          value={value.status ?? ""}
          onChange={(event) => {
            onChange({
              ...value,
              status: (event.target.value || null) as KGQuery["status"],
            });
          }}
        >
          <option value="">{t("kgAllStatuses")}</option>
          {(["candidate", "accepted", "rejected"] as const).map((status) => (
            <option key={status} value={status}>
              {t(statusLabels[status])}
            </option>
          ))}
        </Select>
      </label>
      <label>
        {t("kgVerification")}
        <Select
          aria-label={t("kgVerification")}
          value={value.verification ?? ""}
          onChange={(event) => {
            onChange({
              ...value,
              verification: (event.target.value ||
                null) as KGQuery["verification"],
            });
          }}
        >
          <option value="">{t("kgAllChecks")}</option>
          {(["needs_review", "verified"] as const).map((status) => (
            <option key={status} value={status}>
              {t(statusLabels[status])}
            </option>
          ))}
        </Select>
      </label>
    </div>
  );
}
