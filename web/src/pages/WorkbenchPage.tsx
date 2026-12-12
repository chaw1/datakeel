import { Icon } from "../components/Icon";
import { PageHeader } from "../components/ui";
import { DatasetLedger } from "../features/workbench/DatasetLedger";
import { WorkbenchActivity } from "../features/workbench/WorkbenchActivity";
import { WorkbenchNextSteps } from "../features/workbench/WorkbenchNextSteps";
import { WorkbenchQueues } from "../features/workbench/WorkbenchQueues";
import { WorkbenchSummary } from "../features/workbench/WorkbenchSummary";
import { useI18n } from "../i18n/useI18n";

import type { DashboardSnapshot } from "../app/useDashboard";

import "../features/workbench/workbench-polish.css";

export function WorkbenchPage({
  data,
  loading = false,
  error = "",
}: {
  data: DashboardSnapshot;
  loading?: boolean;
  error?: string;
}) {
  const { t } = useI18n();
  const running = data.tasks.filter((task) =>
    ["RUNNING", "PENDING", "QUEUED"].includes(task.state),
  );
  const alerts = data.datasets
    .filter(({ quality_score: score }) => score != null && score < 60)
    .sort((a, b) => (a.quality_score ?? 0) - (b.quality_score ?? 0));
  const count = data.approvals.length + running.length + alerts.length;
  if (loading || error)
    return (
      <div aria-busy={loading}>
        <PageHeader title={t("workbench")} />
        {loading && <p role="status">{t("loadingData")}</p>}
      </div>
    );
  return (
    <div className="workbench-landing">
      <PageHeader
        title={count ? t("workbenchCount", { count }) : t("workbench")}
        titleClassName="page-title"
        actions={
          <a className="button primary" href="#/datasets">
            <Icon name="database" size={15} />
            {t("studioOpenLibrary")}
          </a>
        }
      />
      <WorkbenchSummary
        datasets={data.datasets.length}
        approvals={data.approvals.length}
        running={running.length}
        alerts={alerts.length}
      />
      {count > 0 && (
        <WorkbenchQueues data={data} running={running} alerts={alerts} />
      )}
      <div className="workbench-columns">
        <DatasetLedger datasets={data.datasets} />
        <WorkbenchNextSteps datasetId={alerts[0]?.id ?? data.datasets[0]?.id} />
      </div>
      <WorkbenchActivity actions={data.actions} datasets={data.datasets} />
    </div>
  );
}
