import { ResourceState } from "../../components/ResourceState";
import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useResource } from "../../lib/useResource";

import { GovernanceLabPolicy } from "./GovernanceLabPolicy";
import { GovernanceLabRouting } from "./GovernanceLabRouting";
import "./governance-lab.css";

import type { components } from "../../api/generated";

export function GovernanceLabPanel() {
  const identity = useResource<
    Pick<components["schemas"]["WorkbenchIndex"], "actor">
  >("/api/production/workbench");
  const { t } = useI18n();
  return (
    <section className="governance-lab" aria-label={t("govLabTitle")}>
      <header>
        <h2>{t("govLabTitle")}</h2>
        <Badge>{t("govLabDryRun")}</Badge>
      </header>
      <div className="gov-lab-panels">
        {identity.value?.actor ? (
          <GovernanceLabPolicy
            key={identity.value.actor}
            actor={identity.value.actor}
          />
        ) : (
          <ResourceState {...identity} onRetry={identity.reload} />
        )}
        <GovernanceLabRouting />
      </div>
    </section>
  );
}
