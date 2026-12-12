import { useState } from "react";

import { replayRevisionCandidates } from "../../../api/production";
import { useI18n } from "../../../i18n/useI18n";
import { downloadJson } from "../downloadJson";

import { CandidateDecisions } from "./CandidateDecisions";

import type {
  CandidatePolicyChanges,
  CandidateReplay,
  ProductionLabel,
  RevisionCandidates,
  TaskWorkbench,
} from "../../../api/production";

type Preview = "loading" | "error" | CandidateReplay | null;
type Policy = RevisionCandidates["pool"]["policy"];
type Labels = readonly ProductionLabel[];

const thresholds = [
  ["min_confidence", "wbPoolConfidence"],
  ["min_box_area", "wbPoolArea"],
  ["nms_iou_threshold", "wbPoolOverlap"],
] as const;

function fields(policy: Policy) {
  return {
    min_confidence: String(policy.min_confidence),
    min_box_area: String(policy.min_box_area),
    nms_iou_threshold: String(policy.nms_iou_threshold),
    exclude_internal_edge: policy.exclude_internal_edge,
  };
}

function changesFor(policy: Policy, inputs: ReturnType<typeof fields>) {
  const changes: CandidatePolicyChanges = {};
  for (const [name] of thresholds) {
    const value = Number(inputs[name]);
    if (
      inputs[name].trim() === "" ||
      !Number.isFinite(value) ||
      value < 0 ||
      (name !== "min_box_area" && value > 1) ||
      (name === "nms_iou_threshold" && value === 0)
    )
      return null;
    if (policy[name] !== value) changes[name] = value;
  }
  if (inputs.exclude_internal_edge !== policy.exclude_internal_edge)
    changes.exclude_internal_edge = inputs.exclude_internal_edge;
  return changes;
}

export function CandidateExperiment({
  source,
  labels,
  sample,
}: {
  source: RevisionCandidates;
  labels: Labels;
  sample: TaskWorkbench["sample"];
}) {
  const { t } = useI18n();
  const { pool } = source;
  const [inputs, setInputs] = useState(() => fields(pool.policy));
  const [result, setResult] = useState<Preview>(null);
  const [active, select] = useState<string | null>(null);
  const inspection = { active, select, sample, source };
  const changes = changesFor(pool.policy, inputs);
  const custom = !changes || Object.keys(changes).length > 0;
  const margin = pool.config.exclude_internal_edge_margin;

  function edit(next: typeof inputs) {
    setInputs(next);
    setResult(null);
    select(null);
  }

  async function preview() {
    if (!changes || result === "loading") return;
    select(null);
    setResult("loading");
    try {
      const report = await replayRevisionCandidates(
        source.task_id,
        source.revision_id,
        changes,
      );
      setResult(report.source_digest === pool.digest ? report : "error");
    } catch {
      setResult("error");
    }
  }

  return (
    <div className="wb-pool-body">
      <div>
        <strong>
          {source.model_name} · {source.model_version}
        </strong>
        <p>
          {t("wbPoolSummary", {
            total: pool.counts.raw_total,
            kept: pool.counts.kept,
            dropped: pool.suppressed.length,
          })}
        </p>
        <p className="muted">{t("wbPoolReadOnly")}</p>
      </div>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void preview();
        }}
      >
        <fieldset disabled={result === "loading"}>
          {thresholds.map(([name, key]) => (
            <label key={name} className="wb-pool-field">
              {t(key)}
              <input
                type="number"
                required
                min={0}
                max={name === "min_box_area" ? undefined : 1}
                step="any"
                value={inputs[name]}
                onChange={(event) => {
                  edit({ ...inputs, [name]: event.target.value });
                }}
              />
            </label>
          ))}
          {margin > 0 ? (
            <label className="wb-pool-edge">
              <input
                type="checkbox"
                checked={inputs.exclude_internal_edge}
                onChange={(event) => {
                  edit({
                    ...inputs,
                    exclude_internal_edge: event.target.checked,
                  });
                }}
              />
              {t("wbPoolEdges", { margin })}
            </label>
          ) : (
            <p className="muted">{t("wbPoolNoEdges")}</p>
          )}
          {!changes && (
            <p role="alert" className="error-text">
              {t("wbPoolInvalid")}
            </p>
          )}
          <div className="wb-pool-actions">
            <button
              className="button primary"
              type="submit"
              disabled={!changes}
            >
              {t(custom ? "wbPoolReplay" : "wbPoolVerify")}
            </button>
            {custom && (
              <button
                type="button"
                onClick={() => {
                  edit(fields(pool.policy));
                }}
              >
                {t("wbPoolOriginal")}
              </button>
            )}
          </div>
        </fieldset>
      </form>
      {result === "loading" && <p role="status">{t("loadingData")}</p>}
      {result === "error" && (
        <p role="alert" className="error-text">
          {t("wbPoolReplayError")}
        </p>
      )}
      {result && typeof result !== "string" && (
        <>
          <div className="wb-pool-results" role="status">
            <strong>
              {t(custom ? "wbPoolPreview" : "wbPoolOriginalVerified")}
            </strong>
            <p>
              {t("wbPoolKept", {
                before: result.before.counts.kept,
                after: result.after.counts.kept,
              })}
            </p>
            <p>
              {t("wbPoolChanges", {
                restored: result.restored.length,
                removed: result.removed.length,
              })}
            </p>
            {result.restored.length > 0 && <p>{t("wbPoolCaution")}</p>}
          </div>
          <CandidateDecisions
            labels={labels}
            changes={result.restored}
            inspection={inspection}
            titleKey="wbPoolRestored"
          />
          <CandidateDecisions
            labels={labels}
            changes={result.removed}
            inspection={inspection}
            titleKey="wbPoolRemoved"
          />
        </>
      )}
      <CandidateDecisions
        labels={labels}
        pool={pool}
        titleKey="wbPoolBaseline"
      />
      <button
        type="button"
        onClick={() => {
          downloadJson(
            source,
            `candidates-${encodeURIComponent(source.revision_id)}.json`,
          );
        }}
      >
        {t("wbPoolExport")}
      </button>
    </div>
  );
}
