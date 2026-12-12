import { useLayoutEffect, useRef, useState } from "react";

import { executePlan } from "../../api/actions";
import { post } from "../../api/client";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

import { exactSelection } from "./query";

import type { ActionPlan, ActionRun, EvidenceSample } from "../../api/types";

type SelectionAction =
  "create_version_from_selection" | "quarantine_files" | "delete_files";

type Review = {
  plan: ActionPlan;
  epoch: number;
  state: "current" | "detached" | "link" | "resolved";
};

/** Each preparation and its eventual receipt belong to the original checked rows. */
export function useEvidenceActions(onDataChanged: () => void) {
  const { t } = useI18n();
  const isComposing = useCompositionGuard();
  const selectionEpoch = useRef(0);
  const [selected, setSelected] = useState<EvidenceSample[]>([]);
  const [review, setReview] = useState<Review | null>(null);
  const [runs, setRuns] = useState<ActionRun[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const selection = exactSelection(selected);
  useLayoutEffect(
    () => () => {
      selectionEpoch.current++;
    },
    [],
  );

  function select(items: EvidenceSample[]) {
    selectionEpoch.current++;
    setSelected(items);
    setError("");
    setReview((current) =>
      current?.state === "current"
        ? { ...current, state: "detached" }
        : current,
    );
  }
  function clearSelection() {
    select([]);
  }
  function reload() {
    setRevision((value) => value + 1);
  }
  function refresh() {
    clearSelection();
    reload();
    onDataChanged();
  }
  function finish(outcome: ActionRun, epoch: number) {
    setRuns((current) => [
      outcome,
      ...current.filter((run) => run.id !== outcome.id),
    ]);
    if (outcome.status === "SUCCEEDED") {
      if (selectionEpoch.current === epoch) clearSelection();
      reload();
    }
    onDataChanged();
  }
  function resolved(target: Review, outcome: ActionRun | null) {
    setReview((current) =>
      current?.plan === target.plan
        ? { ...current, state: "resolved" }
        : current,
    );
    if (outcome) finish(outcome, target.epoch);
    else onDataChanged();
  }
  async function act(action: SelectionAction) {
    if (!selection || busy || isComposing()) return;
    const epoch = selectionEpoch.current;
    setBusy(true);
    setError("");
    setReview(null);
    try {
      const plan = await post<ActionPlan>(`/api/actions/${action}/prepare`, {
        selection,
      });
      const changed = epoch !== selectionEpoch.current;
      if (action === "delete_files" || !plan.reversible || plan.external) {
        setReview({ plan, epoch, state: changed ? "link" : "current" });
        return;
      }
      if (changed) {
        setError(t("evSelectionChanged"));
        return;
      }
      const outcome = await executePlan(plan);
      finish(outcome, epoch);
      if (outcome.status !== "SUCCEEDED" && epoch === selectionEpoch.current)
        setError(outcome.error || t("evActionFailed"));
    } catch (reason) {
      if (epoch === selectionEpoch.current)
        setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }
  return {
    revision,
    reload,
    refresh,
    selected,
    select,
    selectionEpoch,
    selection,
    clearSelection,
    busy,
    error,
    act,
    review,
    resolved,
    // While a completed sheet is mounted, it already shows its own receipt.
    receipts: runs.filter(
      (run) => review?.state !== "resolved" || run.plan_id !== review.plan.id,
    ),
  };
}
