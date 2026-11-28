import { Icon } from "../../components/Icon";
import { Badge, Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { objectHref } from "../object/navigation";

import {
  qualityDimensions,
  qualityIssueMessage,
  qualitySeverity,
} from "./labels";
import { QualitySources } from "./QualitySources";

import type { FileItem, Quality } from "../../api/types";

export function QualityFindings({
  quality,
  active,
  datasetId,
  files,
  onReset,
}: {
  quality: Quality;
  active: string;
  datasetId?: string;
  files: FileItem[];
  onReset: () => void;
}) {
  const { t } = useI18n();
  const issues = quality.issues.filter(
    (issue) => !active || issue.dimension === active,
  );
  const severityOrder: Record<string, number> = {
    critical: 0,
    warning: 1,
    info: 2,
  };
  const ordered = [...issues].sort(
    (a, b) =>
      (severityOrder[a.severity] ?? 3) - (severityOrder[b.severity] ?? 3),
  );
  const dimension = quality.dimensions[active];
  return (
    <section className="quality-findings" aria-label={t("qualityFindings")}>
      <div className="section-heading">
        <h3>
          {active
            ? active in qualityDimensions
              ? t(qualityDimensions[active])
              : active
            : t("qualityFindings")}{" "}
          <span className="count-pill">{issues.length}</span>
        </h3>
        {active ? (
          <Button variant="link" onClick={onReset}>
            {t("polishAllFindings")}
          </Button>
        ) : (
          <span className="small muted">{t("prioritizedForAction")}</span>
        )}
      </div>
      {active && active in quality.dimensions && (
        <div className="quality-measurement">
          <details open>
            <summary>{t("measurementEvidence")}</summary>
            <pre>{JSON.stringify(dimension.details, null, 2)}</pre>
          </details>
          <QualitySources
            details={dimension.details}
            datasetId={datasetId}
            files={files}
          />
        </div>
      )}
      <div className="quality-issue-list" aria-live="polite">
        {ordered.map((issue, index) => (
          <article
            className="quality-issue"
            key={`${issue.dimension}:${issue.code ?? ""}:${String(index)}`}
          >
            <Badge
              tone={
                issue.severity === "critical"
                  ? "danger"
                  : issue.severity === "warning"
                    ? "warn"
                    : "neutral"
              }
            >
              {qualitySeverity(issue.severity, t)}
            </Badge>
            <div>
              <h4>{qualityIssueMessage(issue, quality.dimensions, t)}</h4>
              <p className="small muted">
                {issue.dimension in qualityDimensions
                  ? t(qualityDimensions[issue.dimension])
                  : issue.dimension.replaceAll("_", " ")}
              </p>
              {!active && issue.dimension in quality.dimensions && (
                <details className="quality-issue-evidence">
                  <summary>{t("measurementEvidence")}</summary>
                  <pre>
                    {JSON.stringify(
                      quality.dimensions[issue.dimension].details,
                      null,
                      2,
                    )}
                  </pre>
                  <QualitySources
                    details={quality.dimensions[issue.dimension].details}
                    datasetId={datasetId}
                    files={files}
                  />
                </details>
              )}
            </div>
          </article>
        ))}
        {!issues.length && (
          <div className="quality-clear">
            <Icon name="check" />
            {t(
              active
                ? "polishDimensionClear"
                : "noQualityIssuesFoundWithTheCurrentThresholds",
            )}
          </div>
        )}
      </div>
      {datasetId && (
        <nav
          className="quality-source-links"
          aria-label={t("measurementEvidence")}
        >
          <a
            className="button ui-button"
            href={objectHref({ kind: "dataset", id: datasetId, tab: "files" })}
          >
            {t("polishSourceFiles")}
            <span aria-hidden="true">↗</span>
          </a>
          <a
            className="button ui-button"
            href={objectHref({
              kind: "dataset",
              id: datasetId,
              tab: "evidence",
            })}
          >
            {t("polishSourceEvidence")}
            <span aria-hidden="true">↗</span>
          </a>
        </nav>
      )}
    </section>
  );
}
