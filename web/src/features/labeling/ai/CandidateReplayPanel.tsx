import { useId, useRef, useState } from "react";

import { getRevisionCandidates } from "../../../api/production";
import { useI18n } from "../../../i18n/useI18n";

import { CandidateExperiment } from "./CandidateExperiment";
import "./candidateReplay.css";

import type {
  ProductionLabel,
  RevisionCandidates,
  TaskWorkbench,
} from "../../../api/production";

type PoolState = "closed" | "loading" | "error" | RevisionCandidates;

/** The history owns a separate panel per actor, task, sample and revision. */
export function CandidateReplayPanel({
  taskId,
  revisionId,
  sampleId,
  sample,
  labels,
}: {
  taskId: string;
  revisionId: string;
  sampleId: string;
  sample: TaskWorkbench["sample"];
  labels: readonly ProductionLabel[];
}) {
  const { t } = useI18n();
  const id = useId();
  const generation = useRef(0);
  const [state, setState] = useState<PoolState>("closed");
  const open = state !== "closed";
  async function load() {
    const requestNumber = ++generation.current;
    setState("loading");
    try {
      const source = await getRevisionCandidates(taskId, revisionId);
      if (requestNumber !== generation.current) return;
      setState(
        source.task_id === taskId &&
          source.revision_id === revisionId &&
          source.sample_id === sampleId
          ? source
          : "error",
      );
    } catch {
      if (requestNumber === generation.current) setState("error");
    }
  }
  return (
    <div className="wb-pool" data-wb-replay="">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          if (open) {
            generation.current++;
            setState("closed");
          } else void load();
        }}
      >
        {t("wbPoolTitle")}
      </button>
      <div id={id} hidden={!open}>
        {state === "loading" && <p role="status">{t("loadingData")}</p>}
        {state === "error" && (
          <>
            <p role="alert" className="error-text">
              {t("wbPoolLoadError")}
            </p>
            <button
              type="button"
              onClick={() => {
                void load();
              }}
            >
              {t("retry")}
            </button>
          </>
        )}
        {typeof state !== "string" && (
          <CandidateExperiment source={state} labels={labels} sample={sample} />
        )}
      </div>
    </div>
  );
}
