import { Badge, EmptyState, PageHeader, Surface } from "../components/ui";
import { objectHref } from "../features/object/navigation";
import { QualityLab } from "../features/qualityWorkspace/QualityLab";
import { useI18n } from "../i18n/useI18n";

import type { DatasetSummary } from "../app/useDashboard";

import "../features/quality/quality-polish.css";
import "../features/qualityWorkspace/workspace.css";

export function QualityWorkspacePage({
  datasets,
  alertsOnly,
}: {
  datasets: DatasetSummary[];
  alertsOnly: boolean;
}) {
  const { t } = useI18n();
  const measured = datasets.filter((dataset) => dataset.quality_score != null);
  const alerts = measured.filter(
    (dataset) => (dataset.quality_score ?? 100) < 60,
  );
  const shown = [...(alertsOnly ? alerts : datasets)].sort(
    (a, b) => (a.quality_score ?? Infinity) - (b.quality_score ?? Infinity),
  );
  return (
    <div className="quality-workspace">
      <PageHeader
        title={t("qualityDatasets", { count: shown.length })}
        subtitle={t("polishQualityIntro")}
        actions={
          <label className="quality-alert-toggle">
            <input
              type="checkbox"
              checked={alertsOnly}
              onChange={(event) => {
                window.location.hash = event.target.checked
                  ? "/quality?filter=alerts"
                  : "/quality";
              }}
            />
            {t("qualityAlertFilter")}
          </label>
        }
      />
      <dl className="quality-workspace-summary">
        {(
          [
            ["polishDatasets", datasets.length],
            ["polishMeasured", measured.length],
            ["polishAlerts", alerts.length],
            ["polishUnmeasured", datasets.length - measured.length],
          ] as const
        ).map(([label, count]) => (
          <div key={label} data-warning={label === "polishAlerts" && count > 0}>
            <dt>{t(label)}</dt>
            <dd>{count}</dd>
          </div>
        ))}
      </dl>
      {shown.length > 0 ? (
        <Surface className="table-scroll quality-workspace-table">
          <table>
            <thead>
              <tr>
                <th>{t("sourceDataset")}</th>
                <th>{t("qualityScore")}</th>
                <th>{t("polishStatus")}</th>
                <th>{t("detailsLink")}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((dataset) => (
                <tr key={dataset.id}>
                  <th scope="row">{dataset.name}</th>
                  <td>
                    {dataset.quality_score == null ? (
                      <span className="muted">{t("scoreNotMeasured")}</span>
                    ) : (
                      <div
                        className="quality-workspace-score"
                        data-warning={dataset.quality_score < 60}
                      >
                        <strong>{dataset.quality_score.toFixed(1)}</strong>
                        <div
                          className="quality-workspace-bar"
                          aria-label={t("polishDimensionScore", {
                            dimension: dataset.name,
                          })}
                        >
                          <meter
                            className="quality-native-meter"
                            min={0}
                            max={100}
                            value={Math.max(
                              0,
                              Math.min(100, dataset.quality_score),
                            )}
                            aria-label={t("polishDimensionScore", {
                              dimension: dataset.name,
                            })}
                          />
                          <span
                            style={{
                              width: `${String(Math.max(0, Math.min(100, dataset.quality_score)))}%`,
                            }}
                          />
                        </div>
                      </div>
                    )}
                  </td>
                  <td>
                    <Badge
                      tone={
                        dataset.quality_score == null
                          ? "neutral"
                          : dataset.quality_score < 60
                            ? "warn"
                            : "accent"
                      }
                    >
                      {t(
                        dataset.quality_score == null
                          ? "polishUnmeasured"
                          : dataset.quality_score < 60
                            ? "polishBelowThreshold"
                            : "polishAboveThreshold",
                      )}
                    </Badge>
                  </td>
                  <td>
                    <div className="quality-links">
                      <a
                        href={objectHref({
                          kind: "dataset",
                          id: dataset.id,
                          tab: "history",
                        })}
                      >
                        {t("objHistory")}
                      </a>
                      <a
                        className="text-button"
                        href={objectHref({
                          kind: "dataset",
                          id: dataset.id,
                          tab: "quality",
                        })}
                      >
                        {t("detailsLink")}
                      </a>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Surface>
      ) : (
        <EmptyState
          icon="quality"
          card
          title={t(datasets.length ? "noQualityAlerts" : "polishQualityEmpty")}
          description={t(
            datasets.length ? "polishNoAlertsHint" : "polishQualityEmptyHint",
          )}
          action={
            <a
              className="button ui-button"
              href={alertsOnly && datasets.length ? "#/quality" : "#/datasets"}
            >
              {t(alertsOnly && datasets.length ? "clearFilter" : "evAddData")}
            </a>
          }
        />
      )}
      <QualityLab />
    </div>
  );
}
