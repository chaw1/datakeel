import { useState } from "react";

import { ResourceState } from "../../components/ResourceState";
import { Badge, EmptyState, Select, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { date } from "../../lib/format";
import { useResource } from "../../lib/useResource";

import { money } from "./format";

import type { EvalReport, EvalRunDiff } from "../../api/types";

export function EvalHistoryPanel() {
  const { t, locale } = useI18n();
  const history = useResource<EvalReport[]>("/api/harness/evaluations");
  const [selected, setSelected] = useState("");
  const [against, setAgainst] = useState("");
  const currentId = selected || history.value?.[0]?.id || "";
  const report = history.value?.find((run) => run.id === currentId);
  const diff = useResource<EvalRunDiff>(
    currentId
      ? `/api/harness/evaluations/${encodeURIComponent(currentId)}/diff${against ? `?against=${encodeURIComponent(against)}` : ""}`
      : null,
  );
  const groups = diff.value
    ? [
        {
          label: t("evalRegressed"),
          cases: diff.value.regressed,
          tone: "danger" as const,
        },
        {
          label: t("evalFixed"),
          cases: diff.value.fixed,
          tone: "ok" as const,
        },
        {
          label: t("evalStillFailing"),
          cases: diff.value.unchanged_failed,
          tone: "warn" as const,
        },
      ]
    : [];
  return (
    <Surface as="section" className="eval-history" aria-label={t("evalTitle")}>
      <h2>{t("evalTitle")}</h2>
      <ResourceState {...history} onRetry={history.reload} />
      {history.value?.length === 0 && <EmptyState title={t("evalEmpty")} />}
      {!!history.value?.length && (
        <>
          <div className="section-heading">
            <label>
              {t("evalRun")}
              <Select
                aria-label={t("evalRun")}
                value={currentId}
                onChange={(event) => {
                  setSelected(event.target.value);
                  setAgainst("");
                }}
              >
                {history.value.map((run) => (
                  <option value={run.id} key={run.id}>
                    {date(run.created_at, locale)} · {run.id} · {run.passed}/
                    {run.total}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              {t("evalBaseline")}
              <Select
                aria-label={t("evalBaseline")}
                value={against}
                onChange={(event) => {
                  setAgainst(event.target.value);
                }}
              >
                <option value="">{t("evalAutomatic")}</option>
                {history.value
                  .filter((run) => run.id !== currentId)
                  .map((run) => (
                    <option value={run.id} key={run.id}>
                      {run.id}
                    </option>
                  ))}
              </Select>
            </label>
          </div>
          {report && (
            <p>
              {t("evalPassed", { passed: report.passed, total: report.total })}
            </p>
          )}
          <ResourceState {...diff} onRetry={diff.reload} />
          {diff.value && (
            <>
              {!diff.value.previous_id && <p>{t("evalNoBaseline")}</p>}
              {diff.value.previous_id && (
                <p className="mono">
                  {t("evalBaseline")}: {diff.value.previous_id}
                </p>
              )}
              {diff.value.suite_digest_changed && (
                <p className="warning-text">{t("evalSuiteChanged")}</p>
              )}
              <dl className="trace-metrics">
                <div>
                  <dt>{t("evalPassedDelta")}</dt>
                  <dd>{diff.value.passed_delta ?? t("nA")}</dd>
                </div>
                <div>
                  <dt>{t("evalTokenDelta")}</dt>
                  <dd>{diff.value.token_delta ?? t("nA")}</dd>
                </div>
                <div>
                  <dt>{t("evalCostDelta")}</dt>
                  <dd>
                    {diff.value.cost_delta === null
                      ? t("nA")
                      : money(diff.value.cost_delta, locale)}
                  </dd>
                </div>
              </dl>
              {groups.map((group) => (
                <section key={group.label} aria-label={group.label}>
                  <h3>
                    <Badge tone={group.tone}>
                      {group.label}: {group.cases.length}
                    </Badge>
                  </h3>
                  {group.cases.map((item) => (
                    <div key={item.case_id} className="eval-case">
                      <strong>{item.case_id}</strong>
                      <p>
                        {t("evalTokenDelta")}: {item.token_delta ?? t("nA")} ·{" "}
                        {t("evalCostDelta")}:{" "}
                        {item.cost_delta === null
                          ? t("nA")
                          : money(item.cost_delta, locale)}
                      </p>
                      {!!item.previous_failures.length && (
                        <div>
                          <span>{t("evalPreviousFailures")}</span>
                          <ul>
                            {item.previous_failures.map((failure, index) => (
                              <li key={`${String(index)}:${failure}`}>
                                {failure}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                      {!!item.current_failures.length && (
                        <div>
                          <span>{t("evalCurrentFailures")}</span>
                          <ul>
                            {item.current_failures.map((failure, index) => (
                              <li key={`${String(index)}:${failure}`}>
                                {failure}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  ))}
                </section>
              ))}
              {diff.value.cases
                ?.filter((item) => ["added", "removed"].includes(item.status))
                .map((item) => (
                  <p key={item.case_id}>
                    <Badge tone="neutral">
                      {t(item.status === "added" ? "evalAdded" : "evalRemoved")}
                    </Badge>{" "}
                    {item.case_id}
                  </p>
                ))}
            </>
          )}
        </>
      )}
    </Surface>
  );
}
