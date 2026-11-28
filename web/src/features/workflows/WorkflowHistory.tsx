import { useState } from "react";

import { Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date, shortId } from "../../lib/format";
import { StateBadge } from "../tasks/StateBadge";

import { workflowHref, workflowName } from "./labels";

import type { WorkflowRun } from "../../api/workflows";
import type { MessageKey } from "../../i18n/en";

const statusLabels = {
  PENDING: "pendingState",
  RUNNING: "runningState",
  PAUSED: "workflowPaused",
  FAILED: "failedState",
  INTERRUPTED: "workflowInterrupted",
  SUCCEEDED: "SUCCEEDED",
} as const satisfies Record<WorkflowRun["status"], MessageKey>;

export function WorkflowHistory({ runs }: { runs: WorkflowRun[] }) {
  const { t, locale } = useI18n();
  const [filter, setFilter] = useState<WorkflowRun["status"] | null>(null);
  const totals = new Map<WorkflowRun["status"], number>();
  for (const run of runs)
    totals.set(run.status, (totals.get(run.status) ?? 0) + 1);
  const statuses = (
    Object.keys(statusLabels) as WorkflowRun["status"][]
  ).filter((status) => totals.has(status));
  const active = filter && totals.has(filter) ? filter : null;
  const visible = active ? runs.filter((run) => run.status === active) : runs;
  return (
    <Surface
      as="section"
      className="workflow-history"
      aria-label={t("workflowHistory")}
    >
      <h2>{t("workflowHistory")}</h2>
      {!runs.length ? (
        <p className="muted">{t("workflowNoRuns")}</p>
      ) : (
        <>
          <div
            className="workflow-distribution"
            role="group"
            aria-label={t("wfPolishDistribution")}
          >
            <div className="workflow-distribution-bar" aria-hidden="true">
              {statuses.map((status) => (
                <span
                  key={status}
                  data-state={status}
                  style={{ flexGrow: totals.get(status) }}
                />
              ))}
            </div>
            <div
              className="workflow-history-filters"
              role="group"
              aria-label={t("wfPolishFilter")}
            >
              <button
                type="button"
                aria-pressed={active === null}
                onClick={() => {
                  setFilter(null);
                }}
              >
                {t("wfPolishAllRuns", { count: runs.length })}
              </button>
              {statuses.map((status) => (
                <button
                  key={status}
                  type="button"
                  aria-pressed={active === status}
                  onClick={() => {
                    setFilter(active === status ? null : status);
                  }}
                >
                  <span
                    className="workflow-state-dot"
                    data-state={status}
                    aria-hidden="true"
                  />
                  {t("wfPolishStatusCount", {
                    status: t(statusLabels[status]),
                    count: totals.get(status) ?? 0,
                  })}
                </button>
              ))}
            </div>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th scope="col">{t("workflowsNav")}</th>
                  <th scope="col">{t("workflowStatus")}</th>
                  <th scope="col">{t("createdAt")}</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((run) => (
                  <tr key={run.id}>
                    <th scope="row">
                      <a href={workflowHref(run.id)}>
                        {workflowName(run.workflow_id, t)}
                      </a>
                      <code title={run.id}>
                        <span className="sr-only">{t("runId")} </span>
                        {shortId(run.id)}
                      </code>
                    </th>
                    <td>
                      <StateBadge state={run.status} />
                    </td>
                    <td>
                      <time dateTime={run.created_at}>
                        {date(run.created_at, locale)}
                      </time>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Surface>
  );
}
