import { useEffect, useRef, useState } from "react";

import { decideRelations } from "../../api/kg";
import { ResourceState } from "../../components/ResourceState";
import { Button, Select, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";
import { useResource } from "../../lib/useResource";
import { useGraphSelection } from "../copilot/viewSelection";

import { KGAssetLinks } from "./KGAssetLinks";
import { KGEntities } from "./KGEntities";
import { KGEntityDrawer } from "./KGEntityDrawer";
import { KGEvaluations } from "./KGEvaluations";
import { KGExtractionConfiguration } from "./KGExtractionConfiguration";
import { KGFilters } from "./KGFilters";
import { KGGraphPanel } from "./KGGraphPanel";
import { KGRelationDrawer } from "./KGRelationDrawer";
import { KGRelations } from "./KGRelations";
import { KGReports } from "./KGReports";
import { KGTabs } from "./KGTabs";
import { useKGQuery } from "./useKGQuery";

import "./kg.css";
import "./graph-workspace.css";

import type { workspaceTabs as tabs } from "./labels";
import type { KGEntity, KGQuery, KGRun, KGSchema } from "../../api/kg";
import type { Version } from "../../api/types";
import type { LineageTarget } from "../../app/navigation";
import type { ReactNode } from "react";

export function KGWorkspace({
  datasetId,
  datasetPicker,
  onDataChanged,
  onOpenReceipt,
}: {
  datasetId: string;
  datasetPicker: ReactNode;
  onDataChanged: () => void;
  onOpenReceipt: (target: LineageTarget) => void;
}) {
  const { t } = useI18n();
  const [version, setVersion] = useState("");
  const [tab, setTab] = useState<keyof typeof tabs>("relations");
  const [filters, setFilters] = useState<KGQuery>({ limit: 200 });
  const [revision, setRevision] = useState(0);
  const [relationPage, setRelationPage] = useState(0);
  const positionRef = useRef({ top: 0, left: 0 });
  const [selected, setSelected] = useState<string[]>([]);
  const [relationId, setRelationId] = useState("");
  const [entity, setEntity] = useState<KGEntity | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const isComposing = useCompositionGuard();
  const versions = useResource<Version[]>(
    `/api/datasets/${encodeURIComponent(datasetId)}/versions`,
  );
  const orderedVersions = [...(versions.value ?? [])].sort(
    (a, b) => b.created_at - a.created_at,
  );
  const versionId =
    orderedVersions.find((item) => item.id === version)?.id ??
    orderedVersions.at(0)?.id ??
    "";
  useGraphSelection(
    datasetId,
    tab === "links" ? undefined : versionId,
    !!versionId && !versions.loading && !versions.error,
  );
  const schemas = useResource<KGSchema[]>("/api/kg/schemas");
  const query = {
    ...filters,
    dataset_id: datasetId,
    version_id: versionId || null,
  };
  const resource = useKGQuery(
    "/api/kg/query",
    query,
    revision,
    !versions.loading && !versions.error,
  );
  const runs = useResource<KGRun[]>(
    `/api/kg/runs?${new URLSearchParams({ dataset_id: datasetId, ...(versionId ? { version_id: versionId } : {}) }).toString()}`,
  );
  const pending =
    runs.value?.some(
      (run) => run.status === "queued" || run.status === "running",
    ) ?? false;
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(() => {
      runs.reload();
      setRevision((value) => value + 1);
    }, 2000);
    return () => {
      clearTimeout(timer);
    };
  }, [pending, runs]);
  function refresh() {
    setSelected([]);
    setRevision((value) => value + 1);
    runs.reload();
    onDataChanged();
  }
  async function decide(status: "accepted" | "rejected") {
    if (!selected.length || busy || isComposing()) return;
    setBusy(true);
    setError("");
    setSaved(false);
    try {
      const run = await decideRelations(selected, status, t("kgReviewReason"));
      if (run.status !== "SUCCEEDED")
        throw new Error(run.error || t("evActionFailed"));
      setSaved(true);
      refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }
  const types = [
    ...new Set(
      (schemas.value ?? []).flatMap((schema) =>
        schema.entity_types.map((item) => item.name),
      ),
    ),
  ].sort();
  return (
    <div className="kg-workspace">
      <div className="kg-toolbar">
        {datasetPicker}
        <label>
          {t("kgVersion")}
          <Select
            aria-label={t("kgVersion")}
            value={tab === "links" ? "" : versionId}
            disabled={!versionId || busy || tab === "links"}
            onChange={(event) => {
              setRelationPage(0);
              positionRef.current = { top: 0, left: 0 };
              setVersion(event.target.value);
              setSelected([]);
              setEntity(null);
              setRelationId("");
            }}
          >
            {tab === "links" ? (
              <option value="">{t("kgLatest")}</option>
            ) : (
              !versionId && (
                <option value="">
                  {t(versions.loading ? "loadingData" : "kgNoVersion")}
                </option>
              )
            )}
            {orderedVersions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.id}
              </option>
            ))}
          </Select>
        </label>
        <Button onClick={refresh}>{t("kgRefresh")}</Button>
      </div>
      <ResourceState {...versions} onRetry={versions.reload} />
      <ResourceState {...schemas} onRetry={schemas.reload} />
      {pending && <p role="status">{t("kgPending")}</p>}
      <Surface as="section" className="kg-results">
        <KGTabs tab={tab} onChange={setTab}>
          {(["relations", "entities", "graph"] as string[]).includes(tab) && (
            <KGFilters
              value={filters}
              types={types}
              onChange={(next) => {
                setRelationPage(0);
                positionRef.current = { top: 0, left: 0 };
                setFilters(next);
                setSelected([]);
                setSaved(false);
              }}
            />
          )}
          {error && (
            <p className="error-banner" role="alert">
              {error}
            </p>
          )}
          {saved && <p role="status">{t("kgReviewSaved")}</p>}
          {(tab === "relations" || tab === "entities") && (
            <>
              <ResourceState {...resource} onRetry={refresh} />
              {resource.value?.truncated && (
                <p className="warning-banner">{t("kgBounded")}</p>
              )}
            </>
          )}
          {tab === "relations" && resource.value && (
            <KGRelations
              pageIndex={relationPage}
              onPage={setRelationPage}
              positionRef={positionRef}
              onDecide={(status) => {
                void decide(status);
              }}
              busy={busy}
              relations={resource.value.relations}
              selected={selected}
              onSelect={setSelected}
              onInspect={setRelationId}
            />
          )}
          {tab === "entities" && resource.value && (
            <KGEntities
              entities={resource.value.entities}
              onInspect={setEntity}
            />
          )}
          {tab === "links" && (
            <KGAssetLinks
              key={`${datasetId}:${String(revision)}`}
              datasetId={datasetId}
              onChanged={onDataChanged}
            />
          )}
          {tab === "graph" && !versions.loading && !versions.error && (
            <KGGraphPanel
              query={query}
              revision={revision}
              onInspect={setRelationId}
            />
          )}
          {(tab === "runs" || tab === "proposals") && (
            <>
              <ResourceState {...runs} onRetry={runs.reload} />
              <KGReports
                runs={runs.value ?? []}
                proposalsOnly={tab === "proposals"}
              />
            </>
          )}
          {tab === "evaluations" && <KGEvaluations />}
        </KGTabs>
      </Surface>
      <KGExtractionConfiguration
        key={`${datasetId}:${versionId}`}
        datasetId={datasetId}
        versionId={versionId}
        schemas={schemas.value ?? []}
        onChanged={refresh}
        onOpenReceipt={onOpenReceipt}
      />
      {relationId && (
        <KGRelationDrawer
          key={relationId}
          assertionId={relationId}
          onClose={() => {
            setRelationId("");
          }}
        />
      )}
      {entity && (
        <KGEntityDrawer
          key={entity.asset_ref.asset_id}
          entity={entity}
          versionId={versionId}
          onChanged={refresh}
          onClose={() => {
            setEntity(null);
          }}
        />
      )}
    </div>
  );
}
