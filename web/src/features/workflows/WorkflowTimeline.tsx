import { Icon } from "../../components/Icon";
import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date } from "../../lib/format";
import { StateBadge } from "../tasks/StateBadge";

import { stepLabel, workflowName } from "./labels";
import { isReadStep, stepDuration } from "./presentation";
import { workflowStepSummary, workflowStepTitle } from "./summary";

import type { WorkflowRun } from "../../api/workflows";

const noReadTools = new Set<string>();

export function WorkflowTimeline({
  run,
  readTools = noReadTools,
  busy,
  onResume,
}: {
  run: WorkflowRun;
  readTools?: ReadonlySet<string>;
  busy: boolean;
  onResume: () => void;
}) {
  const { t, locale } = useI18n();
  return (
    <section
      className="card workflow-run"
      aria-label={t("runDetails")}
      data-run-id={run.id}
      data-run-status={run.status}
    >
      <header className="workflow-run-heading">
        <div>
          <span className="eyebrow">{t("runDetails")}</span>
          <h2>{workflowName(run.workflow_id, t)}</h2>
        </div>
        <StateBadge state={run.status} />
      </header>
      <dl className="detail-grid">
        <div>
          <dt>{t("runId")}</dt>
          <dd>
            <code>{run.id}</code>
          </dd>
        </div>
        <div>
          <dt>{t("createdAt")}</dt>
          <dd>{date(run.created_at, locale)}</dd>
        </div>
      </dl>
      {run.error && (
        <p className="error-banner" role="alert">
          {run.error}
        </p>
      )}
      {run.status === "INTERRUPTED" && (
        <p className="muted">{t("workflowInterruptedHint")}</p>
      )}
      {run.status === "PAUSED" && run.pending_plan_id && (
        <div className="workflow-approval" role="status">
          <strong>{t("workflowPaused")}</strong>
          <p>{t("workflowApprovalHint")}</p>
          <div className="workflow-actions">
            <a
              className="button"
              href={`#/approvals?${new URLSearchParams({ plan: run.pending_plan_id, workflow_run: run.id }).toString()}`}
            >
              {t("workflowApproval")}
            </a>
            <button
              className="button primary"
              disabled={busy}
              onClick={onResume}
            >
              {t("workflowResume")}
            </button>
          </div>
        </div>
      )}
      <div className="workflow-timeline-title">
        <h3>{t("workflowSteps")}</h3>
        <span>{t("wfPolishSteps", { count: run.steps.length })}</span>
      </div>
      <ol className="workflow-timeline">
        {run.steps.map((step, index) => {
          const hasOutput = step.output !== null && step.output !== undefined;
          const elapsed = stepDuration(
            step.started_at,
            step.finished_at,
            locale,
          );
          const title = workflowStepTitle(step, locale, t);
          const kind =
            step.type === "approval"
              ? t("wfPolishGate")
              : step.type === "tool" && isReadStep(step, readTools)
                ? t("wfPolishReadStep")
                : stepLabel(step.type, t);
          return (
            <li
              key={step.id}
              data-step-type={step.type}
              data-step-id={step.id}
              data-step-status={step.status}
            >
              <span className="workflow-step-number" aria-hidden="true">
                {index + 1}
              </span>
              <div className="workflow-step-body">
                <div className="workflow-step-heading">
                  <strong>{title}</strong>
                  <StateBadge state={step.status} />
                </div>
                <div className="workflow-step-meta">
                  <code>{step.id}</code>
                  {kind !== title && (
                    <Badge tone={step.type === "approval" ? "warn" : "neutral"}>
                      {kind}
                    </Badge>
                  )}
                  {elapsed !== null && (
                    <span className="workflow-elapsed">
                      <Icon name="clock" size={14} />
                      <span className="sr-only">{t("wfPolishDuration")} </span>
                      {elapsed}
                    </span>
                  )}
                </div>
                <p
                  className="workflow-output-summary"
                  aria-label={t("workflowOutputSummary")}
                >
                  {step.type === "branch" && step.status === "SUCCEEDED" && (
                    <Icon name="lineage" size={15} />
                  )}
                  {workflowStepSummary(step, run, locale, t)}
                </p>
                {step.error && (
                  <p className="error-text" role="alert">
                    {step.error}
                  </p>
                )}
                {hasOutput && (
                  <details>
                    <summary>{t("workflowOutput")}</summary>
                    <pre>{JSON.stringify(step.output, null, 2)}</pre>
                  </details>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
