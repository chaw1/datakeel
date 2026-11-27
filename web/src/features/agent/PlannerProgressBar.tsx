import { useI18n } from "../../i18n/useI18n";

import type { AgentEvent } from "../../api/types";

const stages = [
  "context",
  "parse",
  "resolve",
  "validate",
  "plan",
  "ready",
] as const;
export function PlannerProgressBar({
  stage,
}: {
  stage: NonNullable<AgentEvent["stage"]>;
}) {
  const { t } = useI18n();
  const labels = {
    context: t("plannerContext"),
    parse: t("plannerParse"),
    resolve: t("plannerResolve"),
    validate: t("plannerValidate"),
    plan: t("plannerPlan"),
    ready: t("plannerReady"),
  };
  return (
    <div role="status" className="planner-progress" aria-live="polite">
      <span>
        {t("plannerProgress")}: {labels[stage]}
      </span>
      <progress
        aria-label={t("plannerProgress")}
        max={stages.length}
        value={stages.indexOf(stage) + 1}
      />
    </div>
  );
}
