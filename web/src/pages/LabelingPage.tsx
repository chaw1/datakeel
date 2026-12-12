import { useLayoutEffect, useRef, useState } from "react";

import { Button } from "../components/ui";
import { mutateProduction, actionDetails } from "../features/labeling/actions";
import { FinalizationPanel } from "../features/labeling/FinalizationPanel";
import { allowed } from "../features/labeling/model";
import { ModuleBar } from "../features/labeling/ModuleBar";
import { NoLabelingProjects } from "../features/labeling/NoLabelingProjects";
import { ProjectCockpit } from "../features/labeling/ProjectCockpit";
import { TaskList } from "../features/labeling/TaskList";
import { TaskSearch } from "../features/labeling/TaskSearch";
import { TaskSession } from "../features/labeling/TaskSession";
import { TemplateEditor } from "../features/labeling/TemplateEditor";
import {
  TemplateVersions,
  templateVersions,
} from "../features/labeling/TemplateVersions";
import { useLabelingWorkspace } from "../features/labeling/useLabelingWorkspace";
import { useViewportFill } from "../features/labeling/useViewportFill";
import { useI18n } from "../i18n/useI18n";

import "../features/labeling/workbench.css";
import "../features/labeling/projects.css";
import "../features/labeling/session.css";

export function LabelingPage({ params }: { params: URLSearchParams }) {
  const { t } = useI18n();
  const workspace = useLabelingWorkspace(params);
  const { index, project, task, projectId, view, error, busy } = workspace;
  const page = useRef<HTMLDivElement>(null);
  const focus = !!task && !!project;
  const height = useViewportFill(page, focus);
  const [actionError, setActionError] = useState("");
  const [claiming, setClaiming] = useState(false);
  const [editing, setEditing] = useState(false);
  const waiting = editing || !workspace.queueReady;
  const locked = waiting || busy || claiming;
  const packageId = workspace.packageId;
  const personal = project?.project.workflow_tier === "personal";
  const scopes = project?.effective_scopes;
  const can = (scope: string) =>
    workspace.verified && !!scopes && allowed(scopes, scope);
  const claimScope = useRef(0);
  useLayoutEffect(
    () => () => {
      claimScope.current++;
    },
    [index?.actor, projectId, packageId, view],
  );
  async function claim() {
    if (!project || claiming) return;
    const scope = claimScope.current;
    setClaiming(true);
    setActionError("");
    try {
      const run = await mutateProduction("claim_task", {
        project_id: projectId,
        stage: view === "reviews" ? "review" : "annotation",
        ...(packageId ? { package_id: packageId } : {}),
      });
      if (claimScope.current !== scope) return;
      const details = actionDetails(run);
      if (
        details &&
        typeof details === "object" &&
        "id" in details &&
        typeof details.id === "string"
      ) {
        workspace.cache.invalidate(details.id);
        await workspace.open(details.id);
      }
      workspace.changed();
    } catch (reason) {
      if (claimScope.current !== scope) return;
      setActionError(reason instanceof Error ? reason.message : t("wbError"));
    } finally {
      setClaiming(false);
    }
  }
  const approved =
    project?.progress.counts.find((item) => item.state === "approved")?.count ??
    0;
  const nextTask =
    personal && can("production:annotate")
      ? (project.tasks.find((item) => item.state === "in_progress") ??
        project.tasks.find((item) => item.state === "pending"))
      : undefined;
  const ready =
    !!project &&
    project.progress.total > 0 &&
    approved === project.progress.total &&
    !project.project.finalized_version_id;
  return (
    <div
      ref={page}
      className="wb-page"
      data-focus={focus ? "true" : undefined}
      style={height === undefined ? undefined : { height }}
    >
      {(error || actionError) && (
        <p role="alert" className="error-banner">
          {error || actionError}
        </p>
      )}
      {!index ? (
        error ? (
          <Button onClick={workspace.refreshIndex}>
            {t("wbReloadProjects")}
          </Button>
        ) : (
          <p role="status">{t("wbLoading")}</p>
        )
      ) : !index.projects.length ? (
        <NoLabelingProjects onRefresh={workspace.refreshIndex} />
      ) : (
        <>
          <ModuleBar key={task?.task.id} workspace={workspace} />
          {project && (
            <>
              {(busy || (!task && waiting && !error)) && (
                <p role="status" className="wb-busy">
                  {t("wbLoading")}
                </p>
              )}
              {task ? (
                <TaskSession
                  key={`${index.actor}:${task.task.id}`}
                  task={task}
                  actor={index.actor}
                  canSync={workspace.verified}
                  isIdentityVerified={workspace.isIdentityVerified}
                  project={project}
                  onNavigate={(direction) => {
                    void workspace.navigate(direction);
                  }}
                  navigation={workspace.navigation}
                  notice={
                    workspace.notice === "last"
                      ? t("wbNoNextTask")
                      : workspace.notice === "first"
                        ? t("wbNoPreviousTask")
                        : ""
                  }
                  onChanged={() => {
                    workspace.cache.invalidate(task.task.id);
                    workspace.changed();
                  }}
                  onSnapshot={workspace.receiveTask}
                  registerGuard={workspace.registerGuard}
                />
              ) : view === "cockpit" ? (
                <ProjectCockpit
                  data={project}
                  can={can}
                  onChanged={workspace.changed}
                />
              ) : (
                <section
                  className="wb-task-queue"
                  aria-busy={waiting && !error}
                >
                  <div className="wb-list-heading">
                    <h2>
                      {t(
                        personal
                          ? "wbMyData"
                          : view === "reviews"
                            ? "wbReviewQueue"
                            : "wbMyTasks",
                      )}
                    </h2>
                    <TaskSearch
                      value={workspace.search}
                      onEditing={setEditing}
                      disabled={busy || claiming}
                      onSearch={workspace.searchTasks}
                    />
                    {error && !workspace.queueReady && (
                      <Button onClick={workspace.changed}>{t("retry")}</Button>
                    )}
                    {nextTask && (
                      <Button
                        variant="primary"
                        disabled={locked}
                        icon="arrow"
                        onClick={() => {
                          void workspace.open(nextTask.id);
                        }}
                      >
                        {t(
                          nextTask.state === "in_progress"
                            ? "wbResumeTask"
                            : "wbStartTask",
                        )}
                      </Button>
                    )}
                    {!personal &&
                      can("production:claim") &&
                      can(
                        view === "reviews"
                          ? "production:review"
                          : "production:annotate",
                      ) && (
                        <Button
                          variant="primary"
                          disabled={locked}
                          onClick={() => {
                            void claim();
                          }}
                        >
                          {t(view === "reviews" ? "wbClaimReview" : "wbClaim")}
                        </Button>
                      )}
                  </div>
                  <TaskList
                    disabled={locked}
                    filtered={!!workspace.search}
                    tasks={project.tasks}
                    samples={project.task_samples}
                    risks={project.task_risks}
                    onOpen={(item) => {
                      void workspace.open(item.id);
                    }}
                  />
                  <div className="wb-pagination">
                    <Button
                      size="sm"
                      disabled={locked || workspace.page === 0}
                      onClick={() => {
                        void workspace.paginate(-1);
                      }}
                    >
                      {t("wbPageBack")}
                    </Button>
                    <span>{t("wbPage", { page: workspace.page + 1 })}</span>
                    <Button
                      size="sm"
                      disabled={locked || !project.next_cursor}
                      onClick={() => {
                        void workspace.paginate(1);
                      }}
                    >
                      {t("wbLoadMore")}
                    </Button>
                  </div>
                </section>
              )}
              {!task &&
                (personal ||
                  can("production:finalize") ||
                  can("production:manage")) && (
                  <details
                    key={projectId}
                    className="wb-project-settings"
                    open={ready || templateVersions(project).newer}
                  >
                    <summary>{t("wbProjectTools")}</summary>
                    {can("production:finalize") && (
                      <FinalizationPanel
                        key={`${index.actor}:${projectId}`}
                        projectId={projectId}
                        ready={ready}
                        summary={{
                          tasks: approved,
                          blocked: project.progress.total - approved,
                          datasetId: project.project.dataset_id,
                          versionId: project.project.version_id,
                        }}
                        onChanged={workspace.changed}
                      />
                    )}
                    {personal && (
                      <TemplateVersions
                        data={project}
                        canUpgrade={can("production:manage")}
                        onChanged={workspace.changed}
                      />
                    )}
                    {can("production:manage") && (
                      <TemplateEditor
                        key={`${projectId}:${String((project.latest_template ?? project.template)?.revision)}`}
                        project={project}
                        onChanged={workspace.changed}
                      />
                    )}
                  </details>
                )}
            </>
          )}
        </>
      )}
    </div>
  );
}
