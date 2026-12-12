import { Icon } from "../../components/Icon";
import { Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useClock } from "../../lib/useClock";
import { actionTitle } from "../approvals/approvalActions";
import { objectHref } from "../object/navigation";

import type { Task } from "../../api/types";
import type { DashboardSnapshot, DatasetSummary } from "../../app/useDashboard";

export function WorkbenchQueues({
  data,
  running,
  alerts,
}: {
  data: DashboardSnapshot;
  running: Task[];
  alerts: DatasetSummary[];
}) {
  const { t, locale } = useI18n();
  const now = useClock();
  const approvals = [...data.approvals].sort(
    (a, b) =>
      new Date(a.expires_at).getTime() - new Date(b.expires_at).getTime(),
  );
  return (
    <section aria-label={t("polishQueues")} className="workbench-queues">
      {approvals.length > 0 && (
        <Surface
          as="section"
          className="workbench-queue"
          data-workbench="approvals"
        >
          <header>
            <Icon name="check" />
            <h2>{t("pendingCount", { count: approvals.length })}</h2>
          </header>
          <p className="workbench-queue-hint">{t("polishApprovalHint")}</p>
          <ul>
            {approvals.slice(0, 4).map((plan) => (
              <li key={plan.id}>
                <a href={`#/approvals?plan=${encodeURIComponent(plan.id)}`}>
                  {actionTitle(plan.action_type, t, locale)}{" "}
                  <code title={plan.id}>{plan.id.slice(0, 8)}</code>
                </a>
                <span className="workbench-expiry">
                  {new Date(plan.expires_at).getTime() <= now
                    ? t("expiredLabel")
                    : t("remainingMinutes", {
                        count: Math.ceil(
                          (new Date(plan.expires_at).getTime() - now) / 60_000,
                        ),
                      })}
                </span>
              </li>
            ))}
          </ul>

          <a className="workbench-queue-link" href="#/approvals?status=pending">
            {t("workbenchReview")}
            <span aria-hidden="true">→</span>
          </a>
        </Surface>
      )}
      {alerts.length > 0 && (
        <Surface
          as="section"
          className="workbench-queue"
          data-workbench="quality"
        >
          <header>
            <Icon name="quality" />
            <h2>{t("qualityAlerts", { count: alerts.length })}</h2>
          </header>
          <p className="workbench-queue-hint">{t("polishAlertHint")}</p>
          <ul>
            {alerts.slice(0, 4).map((dataset) => (
              <li key={dataset.id}>
                <a
                  href={objectHref({
                    kind: "dataset",
                    id: dataset.id,
                    tab: "quality",
                  })}
                >
                  {dataset.name}
                </a>
                <strong className="workbench-alert-score">
                  {dataset.quality_score?.toFixed(1)}
                </strong>
              </li>
            ))}
          </ul>

          <a className="workbench-queue-link" href="#/quality?filter=alerts">
            {t("workbenchQuality")}
            <span aria-hidden="true">→</span>
          </a>
        </Surface>
      )}
      {running.length > 0 && (
        <Surface as="section" className="workbench-queue" data-workbench="runs">
          <header>
            <Icon name="workflow" />
            <h2>{t("runningPipelines", { count: running.length })}</h2>
          </header>
          <p className="workbench-queue-hint">{t("polishRunningHint")}</p>
          <ul>
            {running.slice(0, 4).map((task) => (
              <li key={task.id} className="workbench-pipeline">
                <a
                  href={`#/runs?type=pipeline&run=${encodeURIComponent(task.id)}`}
                >
                  {data.datasets.find(
                    (dataset) => dataset.id === task.dataset_id,
                  )?.name ?? t("datasetProcessing")}
                </a>
                <span>{task.progress}%</span>
                <progress
                  max={100}
                  value={task.progress}
                  aria-label={
                    data.datasets.find(
                      (dataset) => dataset.id === task.dataset_id,
                    )?.name ?? t("datasetProcessing")
                  }
                />
              </li>
            ))}
          </ul>

          <a
            className="workbench-queue-link"
            href="#/runs?type=pipeline&state=active"
          >
            {t("workbenchRuns")}
            <span aria-hidden="true">→</span>
          </a>
        </Surface>
      )}
    </section>
  );
}
