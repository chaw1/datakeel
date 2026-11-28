import { Icon } from "../../components/Icon";
import { useI18n } from "../../i18n/useI18n";
import { money } from "../traces/format";

import type { ModelCallTrace } from "../../api/types";

export function CallStatistics({ traces }: { traces: ModelCallTrace[] }) {
  const { t, locale } = useI18n();
  if (!traces.length) return null;
  const timings = traces.map((call) => call.latency_ms).sort((a, b) => a - b);
  const max = timings[timings.length - 1];
  const milliseconds = new Intl.NumberFormat(locale, {
    style: "unit",
    unit: "millisecond",
    maximumFractionDigits: 1,
  });
  const estimated = traces.filter((call) => call.billing_status === "unknown");
  const sumCost = (calls: ModelCallTrace[]) =>
    money(
      calls.reduce((sum, call) => sum + Number(call.cost_usd), 0),
      locale,
    );
  return (
    <section
      className="harness-metrics"
      aria-label={t("tracePolishCallMetrics")}
    >
      <div className="harness-spend">
        <h2>
          <Icon name="report" size={16} />
          {t("recordedCost")}
        </h2>
        <strong>{sumCost(traces)}</strong>
        <span data-estimated={estimated.length > 0}>
          {estimated.length
            ? t("tracePolishEstimated", {
                cost: sumCost(estimated),
                count: estimated.length,
              })
            : t("tracePolishReported")}
        </span>
      </div>
      <div className="harness-latency">
        <h2>
          <Icon name="clock" size={16} />
          {t("tracePolishLatency")}
        </h2>
        <dl>
          {[50, 95].map((p) => {
            const value = timings[Math.ceil((timings.length * p) / 100) - 1];
            return (
              <div key={p}>
                <dt>{t("tracePolishPercentile", { percent: p })}</dt>
                <dd>
                  <span aria-hidden="true" className="harness-latency-track">
                    <span
                      style={{
                        width: `${String(max ? (value / max) * 100 : 0)}%`,
                      }}
                    />
                  </span>
                  {milliseconds.format(value)}
                </dd>
              </div>
            );
          })}
        </dl>
        <span>
          {t("tracePolishSamples", {
            count: timings.length,
            max: milliseconds.format(max),
          })}
        </span>
      </div>
    </section>
  );
}
