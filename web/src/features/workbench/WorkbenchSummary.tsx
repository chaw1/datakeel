import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n/useI18n";

export function WorkbenchSummary({
  datasets,
  approvals,
  running,
  alerts,
}: {
  datasets: number;
  approvals: number;
  running: number;
  alerts: number;
}) {
  const { t } = useI18n();
  const items = [
    ["polishDatasets", datasets, "#/datasets", "database"],
    ["polishApprovals", approvals, "#/approvals?status=pending", "check"],
    ["polishRunning", running, "#/runs?type=pipeline&state=active", "workflow"],
    ["polishAlerts", alerts, "#/quality?filter=alerts", "quality"],
  ] as const;
  return (
    <dl className="workbench-kpis" aria-label={t("polishOverview")}>
      {items.map(([label, value, href, icon]) => (
        <div key={label} data-attention={label === "polishAlerts" && value > 0}>
          <dt>
            <Icon name={icon} />
            {t(label)}
          </dt>
          <dd>
            <a href={href} aria-label={`${t(label)}: ${String(value)}`}>
              {value}
              <span aria-hidden="true">↗</span>
            </a>
          </dd>
        </div>
      ))}
    </dl>
  );
}
