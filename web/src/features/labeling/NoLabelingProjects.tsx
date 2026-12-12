import { useState } from "react";

import { Button, PageHeader, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

const help = "datakeel production --help";
const demo = "datakeel production demo";

export function NoLabelingProjects({ onRefresh }: { onRefresh: () => void }) {
  const { t } = useI18n();
  const [copy, setCopy] = useState<"copied" | "error" | null>(null);
  async function copyDemo() {
    try {
      await navigator.clipboard.writeText(demo);
      setCopy("copied");
    } catch {
      setCopy("error");
    }
  }
  return (
    <div className="wb-start">
      <PageHeader title={t("wbNav")} subtitle={t("wbNoProjects")} />
      <Surface className="wb-guide-card" as="section">
        <h2>{t("wbDemoGuide")}</h2>
        <p>{t("wbDemoDescription")}</p>
        <div className="wb-demo-command">
          <code>{demo}</code>
          <Button
            onClick={() => {
              void copyDemo();
            }}
          >
            {t("wbCopyDemo")}
          </Button>
        </div>
        {copy && (
          <p role="status">
            {t(copy === "copied" ? "wbDemoCopied" : "wbDemoCopyFailed")}
          </p>
        )}
        <p>{t("wbDemoNext")}</p>
        <Button icon="refresh" variant="primary" onClick={onRefresh}>
          {t("wbReloadProjects")}
        </Button>
        <details>
          <summary>{t("wbOwnGuide")}</summary>
          <p>
            {t("wbOwnInstructions")} <code>{help}</code>
          </p>
        </details>
      </Surface>
    </div>
  );
}
