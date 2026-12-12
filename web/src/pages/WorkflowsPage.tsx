import { useState } from "react";

import { ResourceState } from "../components/ResourceState";
import { Button, PageHeader } from "../components/ui";
import { useWorkflowRun } from "../features/workflows/useWorkflowRun";
import { WorkflowCatalog } from "../features/workflows/WorkflowCatalog";
import { WorkflowForm } from "../features/workflows/WorkflowForm";
import { WorkflowHistory } from "../features/workflows/WorkflowHistory";
import { WorkflowTimeline } from "../features/workflows/WorkflowTimeline";
import { useI18n } from "../i18n/useI18n";
import { useResource } from "../lib/useResource";

import type { Dataset, OntologyRegistry } from "../api/types";
import type { WorkflowDefinition, WorkflowRun } from "../api/workflows";

import "../features/workflows/workflows.css";

export function WorkflowsPage({
  datasets,
  onDataChanged,
}: {
  datasets: Dataset[];
  onDataChanged: () => void;
}) {
  const { t } = useI18n();
  const params = new URLSearchParams(window.location.hash.split("?")[1]);
  const definitions = useResource<WorkflowDefinition[]>("/api/workflows");
  const registry = useResource<OntologyRegistry>("/api/ontology");
  const readTools = new Set(registry.value?.functions.map((fn) => fn.id));
  const history = useResource<WorkflowRun[]>("/api/workflows/runs");
  const [selectedId, setSelectedId] = useState(params.get("workflow") ?? "");
  const id = selectedId || definitions.value?.[0]?.id || "";
  const definition = useResource<WorkflowDefinition>(
    id ? `/api/workflows/${encodeURIComponent(id)}` : null,
  );
  const session = useWorkflowRun(params.get("run") ?? "", () => {
    history.reload();
    onDataChanged();
  });
  const [showForm, setShowForm] = useState(!params.has("run"));
  function refresh() {
    definitions.reload();
    registry.reload();
    definition.reload();
    history.reload();
    session.reload();
  }
  return (
    <>
      <PageHeader
        title={t("workflowsNav")}
        subtitle={t("workflowIntro")}
        actions={
          <Button icon="refresh" disabled={session.busy} onClick={refresh}>
            {t("refresh")}
          </Button>
        }
      />
      <ResourceState
        loading={definitions.loading}
        error={definitions.error || history.error}
        onRetry={refresh}
      />
      <div className="workflows-layout">
        <WorkflowCatalog
          definitions={definitions.value}
          selected={showForm ? id : null}
          busy={session.busy}
          readTools={readTools}
          onSelect={(workflowId) => {
            setSelectedId(workflowId);
            setShowForm(true);
            window.history.replaceState(
              null,
              "",
              `/#/workflows?${new URLSearchParams({ workflow: workflowId }).toString()}`,
            );
          }}
        />
        <div className="workflow-main">
          {session.error && (
            <div className="error-banner" role="alert">
              <div>
                {session.interrupted && (
                  <strong>{t("workflowStreamError")}</strong>
                )}
                <p>{session.error}</p>
                <button disabled={session.busy} onClick={session.reload}>
                  {t("workflowReload")}
                </button>
              </div>
            </div>
          )}
          {showForm ? (
            <>
              <ResourceState {...definition} onRetry={definition.reload} />
              {definition.value && (
                <WorkflowForm
                  key={definition.value.id}
                  definition={definition.value}
                  readTools={readTools}
                  datasets={datasets}
                  datasetId={params.get("dataset") ?? ""}
                  busy={session.busy}
                  onStart={(inputs) => {
                    setShowForm(false);
                    void session.start(id, inputs);
                  }}
                />
              )}
            </>
          ) : (
            <>
              <ResourceState
                loading={session.loading}
                error=""
                onRetry={session.reload}
              />
              {session.busy && <p role="status">{t("workflowRunning")}</p>}
              {session.value && (
                <WorkflowTimeline
                  run={session.value}
                  readTools={readTools}
                  busy={session.busy}
                  onResume={() => {
                    void session.resume();
                  }}
                />
              )}
            </>
          )}
        </div>
      </div>
      {history.value && <WorkflowHistory runs={history.value} />}
    </>
  );
}
