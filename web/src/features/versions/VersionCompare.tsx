import { useState } from "react";

import { Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { DiffReview } from "./review/DiffReview";

import type { Pair } from "./review/diff";
import type { Version } from "../../api/types";
import type { SubmitEvent } from "react";

export function VersionCompare({
  versions,
  datasetId,
  onCandidate,
}: {
  versions: Version[];
  datasetId: string;
  onCandidate?: (pair: Pair) => void;
}) {
  const { t } = useI18n();
  const [beforeId, setBefore] = useState("");
  const [afterId, setAfter] = useState("");
  const ordered = [...versions].sort((a, b) => b.created_at - a.created_at);
  const before =
    versions.find((item) => item.id === beforeId)?.id ??
    ordered.at(-1)?.id ??
    "";
  const after =
    versions.find((item) => item.id === afterId)?.id ?? ordered.at(0)?.id ?? "";
  const [pair, setPair] = useState<Pair | null>(null);
  function compare(event: SubmitEvent) {
    event.preventDefault();
    setPair({ before, after });
  }
  return (
    <section className="version-compare" aria-label={t("versionCompare")}>
      <h3>{t("versionCompare")}</h3>
      <p className="muted">{t("versionCompareHint")}</p>
      <form className="version-controls" onSubmit={compare}>
        <label>
          {t("versionBefore")}
          <Select
            aria-label={t("versionBefore")}
            value={before}
            onChange={(e) => {
              setBefore(e.target.value);
              setPair(null);
            }}
          >
            {versions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id}
              </option>
            ))}
          </Select>
        </label>
        <label>
          {t("versionAfter")}
          <Select
            aria-label={t("versionAfter")}
            value={after}
            onChange={(e) => {
              setAfter(e.target.value);
              setPair(null);
            }}
          >
            {versions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id}
              </option>
            ))}
          </Select>
        </label>
        <button
          className="button"
          type="submit"
          disabled={
            versions.length < 2 || !before || !after || before === after
          }
        >
          {t("versionCompare")}
        </button>
      </form>
      {versions.length < 2 && <p>{t("versionNeedTwo")}</p>}
      {pair && pair.before === before && pair.after === after && (
        <DiffReview
          key={JSON.stringify([datasetId, before, after])}
          datasetId={datasetId}
          pair={pair}
          versions={versions}
          onCandidate={onCandidate}
        />
      )}
    </section>
  );
}
