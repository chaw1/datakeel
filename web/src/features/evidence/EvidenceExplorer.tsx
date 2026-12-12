import { useRef, useState } from "react";

import { executePlan } from "../../api/actions";
import { post } from "../../api/client";
import { getEvidence } from "../../api/evidence";
import { Button, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";
import { ActionReceipt } from "../actions/ActionReceipt";
import { PlanCard } from "../actions/PlanCard";
import { useEvidenceSelection } from "../copilot/viewSelection";

import { EvidenceDrawer } from "./EvidenceDrawer";
import { EvidenceEmpty } from "./EvidenceEmpty";
import { EvidenceFilters } from "./EvidenceFilters";
import { EvidenceOverview } from "./EvidenceOverview";
import { EvidenceQueryState } from "./EvidenceQueryState";
import { EvidenceResults } from "./EvidenceResults";
import { EvidenceSelectionBar } from "./EvidenceSelectionBar";
import { EvidenceSlices } from "./EvidenceSlices";
import { exactSelection, initialFilters } from "./query";
import { useEvidenceQuery } from "./useEvidenceQuery";
import { VectorEvidence } from "./VectorEvidence";
import "./evidence-compact.css";
import "./evidence-polish.css";

import type { EvidenceFilters as Filters } from "./query";
import type {
  ActionPlan,
  ActionRun,
  Dataset,
  EvidenceSample,
} from "../../api/types";
import type { LineageTarget } from "../../app/navigation";

export function EvidenceExplorer({
  datasetId,
  onDataChanged,
  onOpenReceipt,
  dataset,
}: {
  datasetId: string;
  onDataChanged: () => void;
  onOpenReceipt: (target: LineageTarget) => void;
  dataset?: Dataset;
}) {
  const { t } = useI18n();
  const isComposing = useCompositionGuard();
  const [filters, setFilters] = useState(initialFilters);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<EvidenceSample[]>([]);
  const selectionEpoch = useRef(0);
  const [detail, setDetail] = useState<EvidenceSample | null>(null);
  const [plan, setPlan] = useState<ActionPlan | null>(null);
  const [run, setRun] = useState<ActionRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const resource = useEvidenceQuery(
    datasetId,
    filters,
    cursors.at(-1) ?? null,
    revision,
  );
  const result = resource.value;
  useEvidenceSelection(datasetId, result?.items, selected, detail);
  const selection = exactSelection(selected);
  function clearSelection() {
    selectionEpoch.current++;
    setSelected([]);
  }
  function refresh() {
    clearSelection();
    setRevision((value) => value + 1);
    onDataChanged();
  }
  function filter(value: Filters) {
    setFilters(value);
    setCursors([null]);
    clearSelection();
    setError("");
  }
  function loadSlice(value: Filters) {
    filter(value);
    setDetail(null);
    setRevision((current) => current + 1);
  }
  async function act(
    action:
      "create_version_from_selection" | "quarantine_files" | "delete_files",
  ) {
    if (!selection || busy || isComposing()) return;
    setBusy(true);
    setError("");
    setPlan(null);
    setRun(null);
    try {
      const prepared = await post<ActionPlan>(
        `/api/actions/${action}/prepare`,
        { selection },
      );
      if (
        action === "delete_files" ||
        !prepared.reversible ||
        prepared.external
      )
        setPlan(prepared);
      else {
        const outcome = await executePlan(prepared);
        setRun(outcome);
        if (outcome.status === "SUCCEEDED") refresh();
        else setError(outcome.error || t("evActionFailed"));
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="evidence-explorer">
      <EvidenceFilters value={filters} onChange={filter}>
        <EvidenceSlices
          datasetId={datasetId}
          filters={filters}
          onLoad={loadSlice}
        />
        <VectorEvidence
          datasetId={datasetId}
          onReviewed={refresh}
          onAdd={async (assertion) => {
            const epoch = selectionEpoch.current;
            const sample = await getEvidence(
              assertion.subject.asset_id,
              assertion.subject.version ?? "",
            );
            if (
              epoch !== selectionEpoch.current ||
              sample.dataset_id !== datasetId ||
              !sample.assertions.some(
                (item) =>
                  item.id === assertion.id &&
                  item.status === assertion.status &&
                  item.decided_at === assertion.decided_at,
              )
            )
              throw new Error(t("vecRestart"));
            setSelected((items) =>
              items.some(
                (item) =>
                  item.asset_ref.asset_id === sample.asset_ref.asset_id &&
                  item.source_version === sample.source_version,
              )
                ? items
                : [...items, sample],
            );
          }}
        />
      </EvidenceFilters>
      <Surface as="section" className="evidence-results-card">
        <div className="evidence-results-heading">
          <div>
            <p role="status">
              {result
                ? t("evResultCount", { count: result.total })
                : t("evIntro")}
            </p>
          </div>
          {result && <EvidenceOverview items={result.items} />}
          <Button
            icon="refresh"
            variant="ghost"
            onClick={() => {
              clearSelection();
              setRevision((value) => value + 1);
            }}
          >
            {t("refreshDataset")}
          </Button>
        </div>
        {selected.length > 0 && (
          <EvidenceSelectionBar
            count={selected.length}
            disabled={!selection || busy || resource.loading}
            busy={busy}
            onClear={clearSelection}
            onAction={(action) => {
              void act(action);
            }}
          />
        )}
        {selected.length > 0 && !selection && (
          <p className="error-banner" role="alert">
            {t("evSelectionScope")}
          </p>
        )}
        {resource.invalid && (
          <p className="error-banner" role="alert">
            {t("evQualityInvalid")}
          </p>
        )}
        {error && (
          <p className="error-banner" role="alert">
            {error}
          </p>
        )}
        <EvidenceQueryState
          {...resource}
          onRetry={() => {
            setRevision((value) => value + 1);
          }}
        />
        {result && (
          <>
            {result.truncated && (
              <p role="status" className="warning-banner">
                {t("evTruncated")}
              </p>
            )}
            {result.items.length &&
            result.items.some((item) => item.assertions.length) ? (
              <EvidenceResults
                items={result.items}
                selected={selected}
                onSelect={setSelected}
                onInspect={setDetail}
                showFootnotes={!detail}
              />
            ) : (
              <EvidenceEmpty
                datasetId={datasetId}
                dataset={dataset}
                filters={filters}
                onChange={filter}
                unextracted={result.items.length > 0}
                sourceVersion={result.items[0]?.source_version}
                onDataChanged={onDataChanged}
                onComplete={refresh}
                onOpenReceipt={onOpenReceipt}
              />
            )}
            <div className="evidence-pagination">
              <Button
                disabled={cursors.length < 2}
                onClick={() => {
                  setCursors((value) => value.slice(0, -1));
                  clearSelection();
                }}
              >
                {t("evPrevious")}
              </Button>
              <span>{t("evPage", { page: cursors.length })}</span>
              <Button
                disabled={!result.next_cursor}
                onClick={() => {
                  setCursors((value) => [...value, result.next_cursor]);
                  clearSelection();
                }}
              >
                {t("evNext")}
              </Button>
            </div>
          </>
        )}
      </Surface>
      {run && <ActionReceipt run={run} onOpenReceipt={onOpenReceipt} />}
      {plan && (
        <div className="evidence-pending-plan">
          <p role="status">{t("evPendingDelete")}</p>
          <PlanCard
            key={plan.id}
            plan={plan}
            onOpenReceipt={onOpenReceipt}
            onResolved={(outcome) => {
              if (outcome?.status === "SUCCEEDED") refresh();
            }}
            onInvalidated={clearSelection}
          />
        </div>
      )}
      {detail && (
        <EvidenceDrawer
          key={`${detail.asset_ref.asset_id}:${detail.source_version}`}
          sample={detail}
          onClose={() => {
            setDetail(null);
          }}
          onReviewed={refresh}
          onOpenGraph={(target) => {
            setDetail(null);
            onOpenReceipt(target);
          }}
        />
      )}
    </div>
  );
}
