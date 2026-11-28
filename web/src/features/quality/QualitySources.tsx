import { useI18n } from "../../i18n/useI18n";
import { objectHref } from "../object/navigation";

import type { FileItem, Quality } from "../../api/types";

export function QualitySources({
  details,
  datasetId,
  files,
}: {
  details: Quality["dimensions"][string]["details"];
  datasetId?: string;
  files: FileItem[];
}) {
  const { t } = useI18n();
  const recorded: unknown = details.media_duplicate_files;
  const ids = Array.isArray(recorded)
    ? recorded.filter((id): id is string => typeof id === "string")
    : [];
  return ids.length ? (
    <section
      className="quality-affected-files"
      aria-label={t("polishAffectedFiles")}
    >
      <p>{t("polishAffectedFiles")}</p>
      <ul>
        {ids.map((id) => (
          <li key={id}>
            <a
              href={objectHref({ kind: "file", id, datasetId, tab: "quality" })}
            >
              {files.find((file) => file.id === id)?.filename ?? id}
            </a>
          </li>
        ))}
      </ul>
    </section>
  ) : (
    <p className="quality-aggregate-hint">{t("polishAggregateHint")}</p>
  );
}
