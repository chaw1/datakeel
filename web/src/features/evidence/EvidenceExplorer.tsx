import { useState } from "react";

import { getEvidence } from "../../api/evidence";
import { Button, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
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
import { initialFilters } from "./query";
import { useEvidenceActions } from "./useEvidenceActions";
import { useEvidenceQuery } from "./useEvidenceQuery";
import { VectorEvidence } from "./VectorEvidence";
import "./evidence-compact.css";
import "./evidence-polish.css";

import type { EvidenceFilters as Filters } from "./query";
import type { Dataset, EvidenceSample } from "../../api/types";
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
  const [filters, setFilters] = useState(initialFilters);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [detail, setDetail] = useState<EvidenceSample | null>(null);
  const {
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
    receipts,
  } = useEvidenceActions(onDataChanged);
  const resource = useEvidenceQuery(
    datasetId,
    filters,
    cursors.at(-1) ?? null,
    revision,
  );
  const result = resource.value;
  useEvidenceSelection(datasetId, result?.items, selected, detail);
  function filter(value: Filters) {
    setFilters(value);
    setCursors([null]);
    clearSelection();
  }
  function loadSlice(value: Filters) {
    filter(value);
    setDetail(null);
    reload();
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
            if (
              !selected.some(
                (item) =>
                  item.asset_ref.asset_id === sample.asset_ref.asset_id &&
                  item.source_version === sample.source_version,
              )
            )
              select([...selected, sample]);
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
              reload();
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
        {review && (
          <div className="evidence-pending-plan">
            {review.state === "current" ? (
              <p role="status">{t("evPendingDelete")}</p>
            ) : (
              review.state !== "resolved" && (
                <p role="status">
                  {t("evPreviousSelection")}{" "}
                  <a
                    href={`#/approvals?${new URLSearchParams({ plan: review.plan.id })}`}
                  >
                    {t("reviewSingleApproval")} · {review.plan.id.slice(0, 8)}
                  </a>
                </p>
              )
            )}
            {review.state !== "link" && (
              <fieldset disabled={review.state === "detached"}>
                <PlanCard
                  key={review.plan.id}
                  plan={review.plan}
                  onOpenReceipt={onOpenReceipt}
                  onResolved={(outcome) => {
                    resolved(review, outcome);
                  }}
                  onInvalidated={() => {
                    if (selectionEpoch.current === review.epoch)
                      clearSelection();
                  }}
                />
              </fieldset>
            )}
          </div>
        )}
        <EvidenceQueryState {...resource} onRetry={reload} />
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
                onSelect={select}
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
      {receipts[0] && (
        <ActionReceipt
          key={receipts[0].id}
          run={receipts[0]}
          onOpenReceipt={onOpenReceipt}
        />
      )}
      {receipts.length > 1 && (
        <details
          key={`history:${receipts[0].id}`}
          className="evidence-receipts"
        >
          <summary>
            {t("evEarlierReceipts", { count: receipts.length - 1 })}
          </summary>
          {receipts.slice(1).map((run) => (
            <ActionReceipt
              key={run.id}
              run={run}
              onOpenReceipt={onOpenReceipt}
            />
          ))}
        </details>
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
