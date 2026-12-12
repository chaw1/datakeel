import { EmptyState, PageHeader, Select, Surface } from "../components/ui";
import { actionSubject } from "../features/actions/actionSubject";
import { actionTitle } from "../features/approvals/approvalActions";
import { objectHref } from "../features/object/navigation";
import { StateBadge } from "../features/tasks/StateBadge";
import { TaskOutcome } from "../features/tasks/TaskOutcome";
import { useI18n } from "../i18n/useI18n";
import { date, timestamp } from "../lib/format";

import type { DashboardSnapshot } from "../app/useDashboard";

export function RunsPage({
  data,
  params,
}: {
  data: DashboardSnapshot;
  params: URLSearchParams;
}) {
  const { t, locale } = useI18n();
  const type = params.get("type") ?? "all";
  const active = params.get("state") === "active";
  const rows = [
    ...data.tasks.map((task) => ({
      id: task.id,
      kind: "pipeline" as const,
      name:
        data.datasets.find((dataset) => dataset.id === task.dataset_id)?.name ??
        t("datasetProcessing"),
      state: task.state,
      partial: task.partial,
      created: timestamp(task.created_at),
      completed: task.finished_at === null ? null : timestamp(task.finished_at),
      href: `#/runs?type=pipeline&run=${encodeURIComponent(task.id)}`,
    })),
    ...data.actions.map((run) => ({
      id: run.id,
      kind: "action" as const,
      subject: actionSubject(run, data.datasets),
      name: run.action_type,
      state: run.status,
      partial: false,
      created: timestamp(run.created_at),
      completed: run.completed_at ? timestamp(run.completed_at) : null,
      href: objectHref({ kind: "action_run", id: run.id }),
    })),
  ]
    .filter(
      (row) =>
        (type === "all" || row.kind === type) &&
        (!active || ["RUNNING", "QUEUED", "PENDING"].includes(row.state)),
    )
    .sort((a, b) => b.created - a.created || a.id.localeCompare(b.id));
  const task = data.tasks.find((item) => item.id === params.get("run"));
  function filter(nextType: string, nextActive: boolean) {
    const query = new URLSearchParams();
    if (nextType !== "all") query.set("type", nextType);
    if (nextActive) query.set("state", "active");
    window.location.hash = `/runs?${query.toString()}`;
  }
  return (
    <>
      <PageHeader
        title={t("pageCount", { name: t("runRecords"), count: rows.length })}
      />
      <div className="table-toolbar">
        <label>
          {t("runType")}{" "}
          <Select
            aria-label={t("runType")}
            value={type}
            onChange={(event) => {
              filter(event.target.value, active);
            }}
            onBlur={(event) => {
              if (event.target.value !== type)
                filter(event.target.value, active);
            }}
          >
            <option value="all">{t("allTypes")}</option>
            <option value="pipeline">{t("pipelineType")}</option>
            <option value="action">{t("actionType")}</option>
          </Select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={active}
            onChange={(event) => {
              filter(type, event.target.checked);
            }}
          />
          {t("activeOnly")}
        </label>
      </div>
      <Surface className="table-scroll">
        <table aria-label={t("runRecords")}>
          <thead>
            <tr>
              <th>{t("runType")}</th>
              <th>{t("runName")}</th>
              <th>{t("runStatus")}</th>
              <th>{t("scheduledAt")}</th>
              <th>{t("duration")}</th>
              <th>{t("detailsLink")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={`${row.kind}:${row.id}`}>
                <td>
                  {t(row.kind === "pipeline" ? "pipelineType" : "actionType")}
                </td>
                <td>
                  {row.kind === "action" ? (
                    <>
                      <span>{actionTitle(row.name, t, locale)}</span>{" "}
                      <code className="action-subject" title={row.id}>
                        {row.subject}
                      </code>
                      <code className="run-code">{row.name}</code>
                    </>
                  ) : (
                    row.name
                  )}
                </td>
                <td>
                  <StateBadge state={row.state} />
                  {row.partial && (
                    <span className="warning-text">
                      {" "}
                      {t("partiallyCompletedShort")}
                    </span>
                  )}
                </td>
                <td>{date(row.created, locale)}</td>
                <td>
                  {row.completed !== null
                    ? t("seconds", {
                        count: Math.max(
                          0,
                          Math.round((row.completed - row.created) / 1000),
                        ),
                      })
                    : "—"}
                </td>
                <td>
                  <a className="text-button" href={row.href}>
                    {t("detailsLink")}
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Surface>
      {!rows.length && (
        <EmptyState
          title={t("noMatchingRuns")}
          description={t("emptyFilteredHint")}
        />
      )}
      {task && (
        <Surface
          as="section"
          className="run-details"
          aria-label={t("runDetailsTitle")}
        >
          <h2>{t("runDetailsTitle")}</h2>
          <a
            className="text-button"
            href={objectHref({
              kind: "dataset",
              id: task.dataset_id,
              tab: "history",
            })}
          >
            {t("openDataset")}
          </a>
          <TaskOutcome task={task} />
          <pre>{JSON.stringify(task, null, 2)}</pre>
        </Surface>
      )}
    </>
  );
}
