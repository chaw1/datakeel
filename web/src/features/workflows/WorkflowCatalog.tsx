import { useId, useRef, useState } from "react";

import { Icon } from "../../components/Icon";
import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { workflowDescription, workflowName } from "./labels";
import { isReadStep } from "./presentation";

import type { WorkflowDefinition } from "../../api/workflows";

export function WorkflowCatalog({
  definitions,
  selected,
  busy,
  readTools,
  onSelect,
}: {
  definitions: WorkflowDefinition[] | null;
  selected: string | null;
  busy: boolean;
  readTools: ReadonlySet<string>;
  onSelect: (id: string) => void;
}) {
  const { t } = useI18n();
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
  const toggle = useRef<HTMLButtonElement>(null);
  return (
    <section className="workflow-list" aria-label={t("workflowDefinitions")}>
      <h2 className="workflow-catalog-heading">
        <span>{t("workflowDefinitions")}</span>
        <button
          ref={toggle}
          className="workflow-catalog-toggle"
          type="button"
          aria-controls={listId}
          aria-expanded={expanded}
          onClick={() => {
            setExpanded(!expanded);
          }}
        >
          <Icon name="workflow" size={17} />
          {t("workflowDefinitions")}
          <Icon name="chevron" size={15} />
        </button>
      </h2>
      <div id={listId} className="workflow-entries" data-expanded={expanded}>
        {definitions?.map((item) => {
          const reads = item.steps.filter((step) =>
            isReadStep(step, readTools),
          ).length;
          const gates = item.steps.filter(
            (step) => step.type === "approval",
          ).length;
          return (
            <button
              key={item.id}
              type="button"
              className={`card ui-surface workflow-card ${selected === item.id ? "selected" : ""}`}
              aria-pressed={selected === item.id}
              disabled={busy}
              onClick={() => {
                onSelect(item.id);
                if (expanded) {
                  setExpanded(false);
                  toggle.current?.focus();
                }
              }}
            >
              <span className="workflow-card-title">
                <Icon name="workflow" />
                <strong>{workflowName(item.id, t, item.name)}</strong>
                <Icon name="chevron" size={15} />
              </span>
              <code>{item.id}</code>
              <span className="workflow-card-description">
                {workflowDescription(item.id, t, item.description)}
              </span>
              <span className="workflow-flags">
                <span>{t("wfPolishSteps", { count: item.steps.length })}</span>
                {reads > 0 && (
                  <Badge>{t("wfPolishReads", { count: reads })}</Badge>
                )}
                {gates > 0 && (
                  <Badge tone="warn">
                    {t("wfPolishGates", { count: gates })}
                  </Badge>
                )}
              </span>
            </button>
          );
        })}
        {definitions?.length === 0 && (
          <p className="muted">{t("workflowNoDefinitions")}</p>
        )}
      </div>
    </section>
  );
}
