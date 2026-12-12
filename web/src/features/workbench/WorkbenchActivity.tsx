import { Icon } from "../../components/Icon";
import { Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date, timestamp } from "../../lib/format";
import { actionSubject } from "../actions/actionSubject";
import { actionTitle } from "../approvals/approvalActions";
import { objectHref } from "../object/navigation";
import { StateBadge } from "../tasks/StateBadge";

import type { ActionRun } from "../../api/types";
import type { DatasetSummary } from "../../app/useDashboard";

export function WorkbenchActivity({
  actions,
  datasets,
}: {
  actions: ActionRun[];
  datasets: DatasetSummary[];
}) {
  const { t, locale } = useI18n();
  const recent = [...actions].sort(
    (a, b) => timestamp(b.created_at) - timestamp(a.created_at),
  );
  const releases = recent
    .filter(
      (run) =>
        run.action_type === "publish_release" && run.status === "SUCCEEDED",
    )
    .slice(0, 3);
  return (
    <div className="workbench-activity-grid">
      <Surface as="section" className="workbench-activity">
        <header>
          <Icon name="clock" />
          <h2>{t("recentActions")}</h2>
          <a href="#/runs?type=action">
            {t("studioActivity")}
            <Icon name="arrow" size={14} />
          </a>
        </header>
        <ul>
          {recent.slice(0, 5).map((run) => (
            <li key={run.id}>
              <a
                title={run.action_type}
                href={objectHref({ kind: "action_run", id: run.id })}
              >
                {actionTitle(run.action_type, t, locale)}{" "}
                <code className="action-subject" title={run.id}>
                  {actionSubject(run, datasets)}
                </code>
              </a>
              <StateBadge state={run.status} />
              <time>{date(run.created_at, locale)}</time>
            </li>
          ))}
        </ul>
        {!recent.length && (
          <p className="workbench-queue-hint">{t("polishActivityEmpty")}</p>
        )}
      </Surface>
      <Surface as="section" className="workbench-activity">
        <header>
          <Icon name="check" />
          <h2>{t("polishReleases")}</h2>
        </header>
        {releases.length > 0 && (
          <p className="workbench-queue-hint">{t("polishReleaseHint")}</p>
        )}
        <ul>
          {releases.map((run) => (
            <li key={run.id}>
              <a href={objectHref({ kind: "action_run", id: run.id })}>
                {datasets.find((dataset) =>
                  run.receipt?.inputs?.some(
                    (input) =>
                      input.asset_type === "dataset" &&
                      input.asset_id === dataset.id,
                  ),
                )?.name ?? t("polishReleaseReceipt")}
              </a>
              <time>{date(run.created_at, locale)}</time>
            </li>
          ))}
        </ul>
        {!releases.length && (
          <p className="workbench-queue-hint">{t("polishReleaseEmpty")}</p>
        )}
      </Surface>
    </div>
  );
}
