import { useId } from "react";

import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n/useI18n";
import { date } from "../../lib/format";
import { objectHref } from "../object/navigation";

import type { Dataset } from "../../api/types";

export function LibraryItem({
  item,
  score,
  onSelect,
}: {
  item: Dataset;
  score: number | null | undefined;
  onSelect: (id: string) => void;
}) {
  const { t, locale } = useI18n();
  const label = useId();
  const target = { kind: "dataset", id: item.id } as const;
  const description =
    typeof item.metadata.description === "string"
      ? item.metadata.description.trim()
      : "";
  return (
    <article className="library-item" aria-labelledby={label}>
      <div className="dataset-card">
        <h2 id={label}>
          <button
            type="button"
            onClick={() => {
              onSelect(item.id);
              window.location.hash = objectHref({ ...target, tab: "facts" });
            }}
            title={item.name}
          >
            <Icon name="database" size={16} />
            <span>{item.name}</span>
          </button>
        </h2>
        {description && <p title={description}>{description}</p>}
      </div>
      <div className="library-data">
        <a href={objectHref({ ...target, tab: "files" })}>
          <span>{t("objFileCount")}</span>
          <strong>{item.file_count.toLocaleString(locale)}</strong>
        </a>
        <a
          href={objectHref({ ...target, tab: "quality" })}
          data-warning={score != null && score < 60}
        >
          <span>{t("objQuality")}</span>
          <strong>
            {score === undefined
              ? "—"
              : score === null
                ? t("scoreNotMeasured")
                : score.toFixed(1)}
          </strong>
        </a>
        <div>
          <span>{t("objCreated")}</span>
          <strong>{date(item.created_at, locale)}</strong>
        </div>
      </div>
      <div className="library-links">
        <a href={objectHref({ ...target, tab: "history" })}>
          {t("objHistory")}
        </a>
        <a href={objectHref({ ...target, tab: "versions" })}>
          {t("versions")} <Icon name="arrow" size={14} />
        </a>
      </div>
    </article>
  );
}
