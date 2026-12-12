import { Icon } from "../../components/Icon";
import { Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { objectHref } from "../object/navigation";

import type { DatasetSummary } from "../../app/useDashboard";

export function DatasetLedger({ datasets }: { datasets: DatasetSummary[] }) {
  const { t, locale } = useI18n();
  const count = new Intl.NumberFormat(locale);
  return (
    <Surface as="section" className="dataset-ledger">
      <header>
        <h2>{t("studioLibrary")}</h2>
        <a href="#/datasets">
          {t("studioAll")} <Icon name="arrow" size={14} />
        </a>
      </header>
      {datasets.length ? (
        <table aria-label={t("studioLibrary")}>
          <thead>
            <tr>
              <th>{t("dataset")}</th>
              <th>{t("studioFiles")}</th>
              <th>{t("qualityScore")}</th>
            </tr>
          </thead>
          <tbody>
            {datasets
              .slice(0, 6)
              .map(({ id, name, file_count: files, quality_score: score }) => (
                <tr key={id}>
                  <th scope="row">
                    <a
                      href={objectHref({ kind: "dataset", id, tab: "facts" })}
                      title={name}
                    >
                      <Icon name="database" size={16} />
                      <span>{name}</span>
                    </a>
                  </th>
                  <td>{count.format(files)}</td>
                  <td>
                    {score === null ? (
                      <span className="muted">{t("scoreNotMeasured")}</span>
                    ) : (
                      <a
                        href={objectHref({
                          kind: "dataset",
                          id,
                          tab: "quality",
                        })}
                        className="ledger-score"
                        data-low={score < 60}
                        aria-label={
                          t("studioScore", { name }) + " " + score.toFixed(1)
                        }
                      >
                        <progress max={100} value={score} aria-hidden="true" />
                        <span>{score.toFixed(1)}</span>
                      </a>
                    )}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      ) : (
        <p>{t("studioEmpty")}</p>
      )}
    </Surface>
  );
}
