import { PageHeader } from "../components/ui";
import { WorkbenchActivity } from "../features/workbench/WorkbenchActivity";
import { WorkbenchNextSteps } from "../features/workbench/WorkbenchNextSteps";
import { WorkbenchQueues } from "../features/workbench/WorkbenchQueues";
import { WorkbenchSummary } from "../features/workbench/WorkbenchSummary";
import { useI18n } from "../i18n/useI18n";

import type { DashboardSnapshot } from "../app/useDashboard";

import "../features/workbench/workbench-polish.css";

export function WorkbenchPage({ data }: { data: DashboardSnapshot }) {
  const { t } = useI18n();
  const running = data.tasks.filter((task) =>
    ["RUNNING", "PENDING", "QUEUED"].includes(task.state),
  );
  const alerts = data.datasets
    .filter(
      (dataset) => dataset.quality_score != null && dataset.quality_score < 60,
    )
    .sort((a, b) => (a.quality_score ?? 0) - (b.quality_score ?? 0));
  return (
    <div className="workbench-landing">
      <PageHeader
        eyebrow={t("polishOverview")}
        title={t("workbenchCount", {
          count: data.approvals.length + running.length + alerts.length,
        })}
        subtitle={t("polishWorkbenchIntro")}
        titleClassName="page-title"
      />
      <WorkbenchSummary
        datasets={data.datasets.length}
        approvals={data.approvals.length}
        running={running.length}
        alerts={alerts.length}
      />
      <WorkbenchNextSteps datasetId={alerts[0]?.id ?? data.datasets[0]?.id} />
      <WorkbenchQueues data={data} running={running} alerts={alerts} />
      <WorkbenchActivity actions={data.actions} datasets={data.datasets} />
    </div>
  );
}
