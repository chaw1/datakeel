import { Icon } from "../../components/Icon";
import { Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date, timestamp } from "../../lib/format";
import { objectHref } from "../object/navigation";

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
        </header>
        <ul>
          {recent.slice(0, 5).map((run) => (
            <li key={run.id}>
              <a href={objectHref({ kind: "action_run", id: run.id })}>
                {run.action_type}
              </a>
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
        <p className="workbench-queue-hint">{t("polishReleaseHint")}</p>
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
