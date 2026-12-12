import { useState } from "react";

import { useI18n } from "../../../i18n/useI18n";

import { CandidateCrop } from "./CandidateCrop";

import type {
  CandidateReplay,
  ProductionLabel,
  RevisionCandidates,
  TaskWorkbench,
} from "../../../api/production";
import type { MessageKey } from "../../../i18n/en";

type Pool = RevisionCandidates["pool"];
type Suppression = Pool["suppressed"][number];
type Props = {
  labels: readonly ProductionLabel[];
} & (
  | { titleKey: "wbPoolBaseline"; pool: Pool }
  | {
      titleKey: "wbPoolRestored" | "wbPoolRemoved";
      changes: CandidateReplay["restored"];
      inspection: {
        active: string | null;
        select: (id: string | null) => void;
        source: RevisionCandidates;
        sample: TaskWorkbench["sample"];
      };
    }
);

const reasonNames: Record<Suppression["reason"], MessageKey> = {
  low_confidence: "wbPoolLowScore",
  small_area: "wbPoolSmallArea",
  internal_edge_truncated: "wbPoolSeam",
  nms_duplicate: "wbPoolDuplicate",
  containment_duplicate: "wbPoolContainment",
};
const PAGE = 5;

/** Preserve distinctions at the exact cutoff, including very small nonzero scores. */
function scorePercent(value: number) {
  return value.toLocaleString("en", {
    style: "percent",
    maximumSignificantDigits: 17,
    notation: value > 0 && value < 1e-7 ? "scientific" : "standard",
  });
}

function originalDecisions(pool: Pool) {
  const dropped = new Map(
    pool.suppressed.map((reason) => [reason.candidate_id, reason]),
  );
  return pool.candidates.map((candidate) => ({
    candidate,
    suppression: dropped.get(candidate.candidate_id),
  }));
}

/** Each changed box carries the reason from whichever selection suppressed it. */
export function CandidateDecisions(props: Props) {
  const { t } = useI18n();
  const [limit, setLimit] = useState(PAGE);
  const baseline = props.titleKey === "wbPoolBaseline";
  const items = baseline ? originalDecisions(props.pool) : props.changes;
  if (!items.length) return null;
  const names = new Map(props.labels.map((label) => [label.id, label.name]));
  return (
    <details className="wb-pool-list" open={!baseline}>
      <summary>{t(props.titleKey, { count: items.length })}</summary>
      <p className="muted">{t("wbPoolCoordinates")}</p>
      <ul aria-label={t(props.titleKey, { count: items.length })}>
        {items.slice(0, limit).map(({ candidate, suppression }) => {
          const id = candidate.candidate_id;
          const name = names.get(candidate.label) ?? candidate.label;
          const expanded = !baseline && props.inspection.active === id;
          const action = t(expanded ? "wbPoolHideCrop" : "wbPoolInspect");
          return (
            <li key={candidate.candidate_id}>
              <strong>{name}</strong>
              {" · "}
              {candidate.confidence == null
                ? t("wbUnavailable")
                : scorePercent(candidate.confidence)}
              <div>
                {suppression
                  ? t(reasonNames[suppression.reason])
                  : t("wbPoolKeptBox")}
              </div>
              <code>
                {candidate.candidate_id} ·{" "}
                {candidate.scale === "whole"
                  ? t("wbPoolWhole")
                  : candidate.tile_id}
              </code>
              <code>[{candidate.box.join(", ")}]</code>
              {suppression?.retained_id && (
                <span>
                  {t("wbPoolReplaced", { id: suppression.retained_id })}
                </span>
              )}
              {!baseline && (
                <button
                  type="button"
                  className="wb-pool-inspect"
                  aria-label={`${action} · ${id}`}
                  aria-expanded={expanded}
                  onClick={() => {
                    props.inspection.select(expanded ? null : id);
                  }}
                >
                  {action}
                </button>
              )}
              {expanded && (
                <CandidateCrop
                  name={name}
                  candidate={candidate}
                  sample={props.inspection.sample}
                  source={props.inspection.source}
                />
              )}
            </li>
          );
        })}
      </ul>
      {items.length > limit && (
        <button
          type="button"
          onClick={() => {
            setLimit(limit + PAGE);
          }}
        >
          {t("wbPoolMore", { count: Math.min(PAGE, items.length - limit) })}
        </button>
      )}
    </details>
  );
}
