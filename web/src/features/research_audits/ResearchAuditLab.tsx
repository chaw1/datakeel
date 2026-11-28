import { useId, useRef, useState } from "react";

import { Badge, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { AuditPanel } from "./AuditPanel";

import type { AuditId } from "./researchAuditsApi";
import type { KeyboardEvent } from "react";

import "./research-audits.css";

const tabs = [
  { id: "label-ranking", label: "auditLabelTab" },
  { id: "review-batches", label: "auditReviewTab" },
  { id: "metric-verify", label: "auditMetricTab" },
] as const;

export function ResearchAuditLab() {
  const { t } = useI18n();
  const prefix = useId();
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [active, setActive] = useState<AuditId>("label-ranking");

  function navigate(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const next: Partial<Record<string, number>> = {
      ArrowRight: (index + 1) % tabs.length,
      ArrowLeft: (index + tabs.length - 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    };
    const target = next[event.key];
    if (target === undefined) return;
    event.preventDefault();
    setActive(tabs[target].id);
    tabRefs.current[target]?.focus();
  }

  return (
    <Surface as="section" className="research-audits" aria-labelledby={prefix}>
      <header className="research-audits-heading">
        <h2 id={prefix}>{t("auditLabTitle")}</h2>
        <Badge tone="neutral">{t("auditDryRun")}</Badge>
      </header>
      <div
        className="research-audits-tabs"
        role="tablist"
        aria-labelledby={prefix}
      >
        {tabs.map(({ id, label }, i) => (
          <button
            type="button"
            role="tab"
            key={id}
            id={`${prefix}-tab-${id}`}
            aria-controls={`${prefix}-panel-${id}`}
            aria-selected={id === active}
            tabIndex={active === id ? 0 : -1}
            ref={(node) => {
              tabRefs.current[i] = node;
            }}
            onKeyDown={(event) => {
              navigate(event, i);
            }}
            onClick={() => {
              setActive(id);
            }}
          >
            {t(label)}
          </button>
        ))}
      </div>
      {tabs.map(({ id }) => (
        <div
          key={id}
          role="tabpanel"
          id={`${prefix}-panel-${id}`}
          aria-labelledby={`${prefix}-tab-${id}`}
          hidden={active !== id}
        >
          <AuditPanel id={id} active={active === id} />
        </div>
      ))}
    </Surface>
  );
}
