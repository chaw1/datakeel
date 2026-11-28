import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n/useI18n";
import { agentHref } from "../agent/agentLink";

export function WorkbenchNextSteps({ datasetId }: { datasetId?: string }) {
  const { t } = useI18n();
  const items = [
    {
      title: "polishAudit",
      hint: "polishAuditHint",
      icon: "quality",
      href: datasetId
        ? agentHref({ dataset_id: datasetId }, t("polishAuditPrompt"))
        : "#/datasets",
    },
    {
      title: "polishInspect",
      hint: "polishInspectHint",
      icon: "evidence",
      href: "#/evidence",
    },
    {
      title: "polishAssistant",
      hint: "polishAssistantHint",
      icon: "agent",
      href: agentHref({}, t("polishAssistantPrompt")),
    },
  ] as const;
  return (
    <section className="workbench-next" aria-label={t("polishNextSteps")}>
      <h2>{t("polishNextSteps")}</h2>
      <div className="workbench-shortcuts">
        {items.map((item) => (
          <a key={item.title} href={item.href}>
            <Icon name={item.icon} />
            <div>
              <strong>{t(item.title)}</strong>
              <p>{t(item.hint)}</p>
            </div>
            <span aria-hidden="true">↗</span>
          </a>
        ))}
      </div>
    </section>
  );
}
