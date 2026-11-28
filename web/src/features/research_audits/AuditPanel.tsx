import { useMemo, useState } from "react";

import { Button, Input, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { editParameter } from "./editParameter";
import { labelExample, metricExample, reviewExample } from "./examples";
import { LabelResults } from "./LabelResults";
import { MetricResults } from "./MetricResults";
import { previewAudit } from "./researchAuditsApi";
import { ReviewResults } from "./ReviewResults";

import type { AuditId, AuditResult } from "./researchAuditsApi";

const audits = {
  "label-ranking": { example: labelExample, hint: "auditLabelHint" },
  "review-batches": { example: reviewExample, hint: "auditReviewHint" },
  "metric-verify": { example: metricExample, hint: "auditMetricHint" },
} as const;

function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function parseObject(text: string) {
  try {
    const value: unknown = JSON.parse(text);
    return isObject(value) ? value : null;
  } catch {
    return null;
  }
}

export function AuditPanel({ id, active }: { id: AuditId; active: boolean }) {
  const { t } = useI18n();
  const [text, setText] = useState(() =>
    JSON.stringify(audits[id].example, null, 2),
  );
  const [result, setResult] = useState<AuditResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useMemo(() => parseObject(text), [text]);

  function edit(next: string) {
    setText(next);
    setError(null);
    setResult(null);
  }

  async function run() {
    if (!input || busy) return;
    setResult(null);
    setError(null);
    setBusy(true);
    try {
      setResult(await previewAudit(id, text));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  if (!active) return null;
  const policy = isObject(input?.policy) ? input.policy : {};
  const parameter =
    id === "review-batches" ? "max_cluster_size" : "max_instances";
  const cap =
    input && parameter in input
      ? input[parameter]
      : id === "review-batches"
        ? 8
        : 32;
  return (
    <>
      <p className="research-audits-hint">{t(audits[id].hint)}</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void run();
        }}
      >
        <fieldset disabled={busy}>
          <div className="research-audits-controls">
            {id === "label-ranking" ? (
              <label>
                {t("auditRankMetric")}
                <Select
                  disabled={!input}
                  value={
                    typeof policy.metric === "string"
                      ? policy.metric
                      : "self_confidence"
                  }
                  onChange={(event) => {
                    edit(
                      editParameter(
                        text,
                        ["policy", "metric"],
                        event.target.value,
                      ),
                    );
                  }}
                >
                  <option value="self_confidence">{t("auditSelf")}</option>
                  <option value="normalized_margin">{t("auditMargin")}</option>
                </Select>
              </label>
            ) : (
              <label>
                {t(id === "review-batches" ? "auditClusterCap" : "auditBudget")}
                <Input
                  type="number"
                  disabled={!input}
                  min={1}
                  max={id === "review-batches" ? 2000 : 32}
                  step={1}
                  required
                  value={typeof cap === "number" ? cap : ""}
                  onChange={(event) => {
                    edit(
                      editParameter(
                        text,
                        [parameter],
                        event.target.valueAsNumber,
                      ),
                    );
                  }}
                />
              </label>
            )}
            <Button
              onClick={() => {
                edit(JSON.stringify(audits[id].example, null, 2));
              }}
            >
              {t("auditExample")}
            </Button>
          </div>
          <label className="research-audits-editor">
            {t("auditInput")}
            <textarea
              rows={7}
              spellCheck={false}
              value={text}
              aria-invalid={!input}
              onChange={(event) => {
                edit(event.target.value);
              }}
            />
          </label>
          {!input && <p role="alert">{t("auditInvalidJson")}</p>}
          <Button variant="primary" type="submit" disabled={!input || busy}>
            {t(busy ? "auditRunning" : "auditRun")}
          </Button>
        </fieldset>
      </form>
      {error && <p role="alert">{t("auditError", { message: error })}</p>}
      {result && (
        <section
          className="research-audits-results"
          aria-label={t("auditResults")}
        >
          <h3 aria-live="polite">{t("auditResults")}</h3>
          {result.id === "label-ranking" && (
            <LabelResults report={result.data} />
          )}
          {result.id === "review-batches" && (
            <ReviewResults report={result.data} />
          )}
          {result.id === "metric-verify" && (
            <MetricResults report={result.data} />
          )}
        </section>
      )}
    </>
  );
}
