import {
  lazy,
  Suspense,
  useCallback,
  useDeferredValue,
  useEffect,
  useState,
} from "react";

import { CopilotDrawer } from "../features/copilot/CopilotDrawer";
import { derivePageContext } from "../features/copilot/pageContext";
import {
  SelectionContext,
  type ViewSelection,
} from "../features/copilot/viewSelection";
import { useWorkspace } from "../features/datasets/useWorkspace";
import { objectHref } from "../features/object/navigation";
import { useI18n } from "../i18n/useI18n";
import { WorkbenchPage } from "../pages/WorkbenchPage";

import { lineageHref } from "./lineageNavigation";
import { isOperationPage } from "./navigation";
import { OperationsWorkspace } from "./OperationsWorkspace";
import { RouteErrorBoundary } from "./RouteErrorBoundary";
import { useRoute } from "./routing";
import { Sidebar } from "./Sidebar";
import { Topbar } from "./Topbar";
import { useActorIdentity } from "./useActorIdentity";
import { useDashboard } from "./useDashboard";
import { useLegacyRoute } from "./useLegacyRoute";
import { useSidebarState } from "./useSidebarState";

import type { Page, LineageTarget } from "./navigation";
import type { ObjectTab, ObjectTarget } from "../features/object/navigation";

const ObjectPage = lazy(() =>
  import("../features/object/ObjectPage").then((module) => ({
    default: module.ObjectPage,
  })),
);

const LabelingPage = lazy(() =>
  import("../pages/LabelingPage").then((module) => ({
    default: module.LabelingPage,
  })),
);

const LibraryPage = lazy(() =>
  import("../pages/LibraryPage").then((module) => ({
    default: module.LibraryPage,
  })),
);

const QualityRulesPage = lazy(() =>
  import("../pages/QualityRulesPage").then((module) => ({
    default: module.QualityRulesPage,
  })),
);

const QualityWorkspacePage = lazy(() =>
  import("../pages/QualityWorkspacePage").then((module) => ({
    default: module.QualityWorkspacePage,
  })),
);

const RunsPage = lazy(() =>
  import("../pages/RunsPage").then((module) => ({ default: module.RunsPage })),
);

export default function App() {
  const { t } = useI18n();
  const requestedRoute = useRoute();
  useLegacyRoute(requestedRoute);
  // Keep the current view until the next page's code is ready.
  const route = useDeferredValue(requestedRoute);
  const workspace = useWorkspace(undefined, false);
  const dashboard = useDashboard();
  const sidebar = useSidebarState();
  const identity = useActorIdentity();
  const [conversationId, setConversationId] = useState("");
  const [copilotOpen, setCopilotOpen] = useState(false);
  const [copilotPrompt, setCopilotPrompt] = useState("");
  const {
    datasets,
    selected,
    selectedId,
    setSelectedId,
    setRefresh,
    loading,
    error,
  } = workspace;
  const page = route.page;
  const [objectName, setObjectName] = useState({ key: "", name: "" });
  const receiveObjectName = useCallback(
    (target: ObjectTarget, name: string) => {
      setObjectName({ key: `${target.kind}:${target.id}`, name });
    },
    [],
  );
  const currentObjectName =
    route.object && objectName.key === `${route.object.kind}:${route.object.id}`
      ? objectName.name
      : undefined;
  function navigate(next: Page) {
    const tabs: Partial<Record<Page, ObjectTab>> = {
      overview: "facts",
      files: "files",
      versions: "versions",
      report: "report",
      datasheets: "datasheets",
      lineage: "relations",
    };
    const tab = tabs[next];
    if (tab && selectedId)
      window.location.hash = objectHref({
        kind: "dataset",
        id: selectedId,
        tab,
      });
    else
      window.location.hash = `/${next === "tasks" ? "runs?type=pipeline" : next === "action-runs" ? "runs?type=action" : next}`;
  }
  const reload = dashboard.reload;
  const changed = useCallback(() => {
    setRefresh((n) => n + 1);
    reload();
  }, [setRefresh, reload]);
  useEffect(() => {
    window.addEventListener("online", changed);
    return () => {
      window.removeEventListener("online", changed);
    };
  }, [changed]);
  function openReceipt(target: LineageTarget) {
    window.location.hash = lineageHref(target);
    changed();
  }
  const [viewSelection, setViewSelection] = useState<ViewSelection | null>(
    null,
  );
  const copilotContext = derivePageContext(
    route,
    viewSelection
      ? datasets.find((item) => item.id === viewSelection.datasetId)
      : undefined,
    currentObjectName,
    error ? null : viewSelection,
  );
  const toggleCopilot = useCallback(() => {
    setCopilotOpen((current) => !current);
  }, []);
  const closeCopilot = useCallback(() => {
    setCopilotOpen(false);
  }, []);
  const openCopilotWithPrompt = useCallback((prompt: string) => {
    setCopilotPrompt(prompt);
    setCopilotOpen(true);
  }, []);
  const routeLoading = (
    <p className="resource-loading" role="status">
      {t("loadingData")}
    </p>
  );
  return (
    <div
      className="app-shell"
      data-sidebar-collapsed={sidebar.collapsed ? "true" : undefined}
    >
      <Sidebar
        identity={identity}
        page={page}
        datasets={datasets}
        pending={dashboard.pendingCount}
        error={error || dashboard.error}
        objectKind={route.object?.kind}
        collapsed={sidebar.collapsed}
        collapsedGroups={sidebar.collapsedGroups}
        onToggleCollapsed={sidebar.toggleCollapsed}
        onToggleGroup={sidebar.toggleGroup}
      />
      <div className="main-shell">
        <Topbar
          page={page}
          navigate={navigate}
          selected={selected}
          objectName={currentObjectName}
          objectKind={route.object?.kind}
          objectTab={route.object?.tab}
          params={route.params}
          identity={identity}
          copilotOpen={copilotOpen}
          onToggleCopilot={toggleCopilot}
          onOpenCopilot={openCopilotWithPrompt}
        />
        <main>
          {(error || dashboard.error) && (
            <div className="error-banner" role="alert">
              <span>{error || dashboard.error}</span>
              <button onClick={changed}>{t("retry")}</button>
            </div>
          )}
          <SelectionContext.Provider value={setViewSelection}>
            <Suspense fallback={routeLoading}>
              <RouteErrorBoundary key={page} errorMessage={t("wbError")}>
                {route.redirect ? (
                  routeLoading
                ) : page === "workbench" ? (
                  <WorkbenchPage
                    data={dashboard.value}
                    loading={dashboard.loading}
                    error={dashboard.error}
                  />
                ) : page === "labeling" ? (
                  <LabelingPage params={route.params} />
                ) : page === "datasets" ? (
                  <LibraryPage
                    summaries={dashboard.value.datasets}
                    datasets={datasets}
                    loading={loading}
                    setRefresh={setRefresh}
                    setSelectedId={setSelectedId}
                    navigate={navigate}
                  />
                ) : page === "object" && route.object ? (
                  <ObjectPage
                    key={`${route.object.kind}:${route.object.id}`}
                    target={route.object}
                    onDataChanged={changed}
                    onNameChange={receiveObjectName}
                  />
                ) : page === "runs" ? (
                  <RunsPage data={dashboard.value} params={route.params} />
                ) : page === "quality-rules" ? (
                  <QualityRulesPage params={route.params} />
                ) : page === "quality" ? (
                  <QualityWorkspacePage
                    datasets={dashboard.value.datasets}
                    alertsOnly={route.params.get("filter") === "alerts"}
                  />
                ) : isOperationPage(page) ? (
                  <OperationsWorkspace
                    key={`${page}:${route.params.toString()}`}
                    page={page}
                    datasets={datasets}
                    datasetId={selectedId}
                    conversationId={conversationId}
                    onConversation={setConversationId}
                    onTrace={(id) => {
                      setConversationId(id);
                      navigate("traces");
                    }}
                    onOpenReceipt={openReceipt}
                    onDataChanged={changed}
                  />
                ) : (
                  routeLoading
                )}
              </RouteErrorBoundary>
            </Suspense>
          </SelectionContext.Provider>
          <footer className="page-footer">
            <span>{t("localWorkspaceFooter")}</span>
            <span>{t("datakeel")}</span>
          </footer>
        </main>
      </div>
      <CopilotDrawer
        route={route}
        open={copilotOpen}
        summary={copilotContext}
        draftPrompt={copilotPrompt}
        onClearDraft={() => {
          setCopilotPrompt("");
        }}
        onToggle={toggleCopilot}
        onClose={closeCopilot}
        onConversation={setConversationId}
        onOpenReceipt={openReceipt}
        onDataChanged={changed}
      />
    </div>
  );
}
