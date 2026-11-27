import { ResourceState } from "../../components/ResourceState";
import { EmptyState, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useResource } from "../../lib/useResource";

import type { AgentOpsSummary } from "../../api/types";

export function OpsOverview({ conversationId }: { conversationId: string }) {
  const { t, locale } = useI18n();
  const resource = useResource<AgentOpsSummary>(
    `/api/harness/ops${conversationId ? `?conversation_id=${encodeURIComponent(conversationId)}` : ""}`,
  );
  const summary = resource.value;
  const percent = (value: number) =>
    new Intl.NumberFormat(locale, {
      style: "percent",
      maximumFractionDigits: 1,
    }).format(value);
  return (
    <Surface as="section" className="ops-overview" aria-label={t("opsTitle")}>
      <h2>{t("opsTitle")}</h2>
      <ResourceState {...resource} onRetry={resource.reload} />
      {summary && (
        <>
          <p className="muted">
            {t("opsWindow", { count: summary.window_calls })}
          </p>
          <dl className="trace-metrics">
            <div>
              <dt>{t("opsCacheHit")}</dt>
              <dd>{percent(summary.cache.cache_hit_ratio)}</dd>
            </div>
            <div>
              <dt>{t("opsLoop")}</dt>
              <dd>{summary.guardrails.loop_guard_blocks}</dd>
            </div>
            <div>
              <dt>{t("opsCanary")}</dt>
              <dd>{summary.guardrails.canary_blocks}</dd>
            </div>
            <div>
              <dt>{t("opsBudget")}</dt>
              <dd>{summary.guardrails.budget_blocks}</dd>
            </div>
            <div>
              <dt>{t("opsApproval")}</dt>
              <dd>{summary.guardrails.approval_pauses}</dd>
            </div>
            <div>
              <dt>{t("opsMaxTurns")}</dt>
              <dd>{summary.guardrails.max_turn_stops}</dd>
            </div>
          </dl>
          <h3>{t("opsTools")}</h3>
          {!summary.tools.length ? (
            <EmptyState title={t("opsNoTools")} />
          ) : (
            <div className="table-scroll">
              <table className="cost-table">
                <thead>
                  <tr>
                    <th>{t("opsTool")}</th>
                    <th>{t("toolCallCount")}</th>
                    <th>{t("SUCCEEDED")}</th>
                    <th>{t("FAILED")}</th>
                    <th>{t("opsFailureRate")}</th>
                    <th>{t("opsAvgLatency")}</th>
                    <th>{t("opsP95Latency")}</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.tools.map((tool) => (
                    <tr key={tool.name}>
                      <td>
                        <code>{tool.name}</code>
                      </td>
                      <td>{tool.calls}</td>
                      <td>{tool.succeeded}</td>
                      <td>{tool.failed}</td>
                      <td>{percent(tool.failure_rate)}</td>
                      <td>{tool.avg_latency_ms.toFixed(1)}</td>
                      <td>{tool.p95_latency_ms.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Surface>
  );
}
