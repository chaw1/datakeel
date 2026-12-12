import { useI18n } from "../../i18n/useI18n";
import { ResearchAuditLab } from "../research_audits/ResearchAuditLab";

export function QualityLab() {
  const { t } = useI18n();
  return (
    <details className="quality-lab">
      <summary>
        {t("objAuditTools")} <span>{t("auditLabTitle")}</span>
      </summary>
      <ResearchAuditLab />
    </details>
  );
}
