import { useId, useState } from "react";

import { Badge, Button, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { agentHref } from "../agent/agentLink";

import { viewMessages, workbenchViews } from "./model";

import type { WorkbenchView } from "./model";
import type { useLabelingWorkspace } from "./useLabelingWorkspace";

/** One compact row: project, package, progress, role views and the server identity. */
export function ModuleBar({
  workspace,
}: {
  workspace: ReturnType<typeof useLabelingWorkspace>;
}) {
  const id = useId();
  const [showProject, setShowProject] = useState(false);
  const { t } = useI18n();
  const { index, project, projectId, packageId, view, task } = workspace;
  if (!index) return null;
  const personal = project?.project.workflow_tier === "personal";
  const complete =
    project?.progress.counts
      .filter((item) => ["approved", "finalized"].includes(item.state))
      .reduce((sum, item) => sum + item.count, 0) ?? 0;
  const views: WorkbenchView[] =
    project && (personal || workspace.verified)
      ? workbenchViews(personal, project.effective_scopes)
      : [];
  return (
    <div className="wb-module-bar">
      <h1 className="sr-only">{t("wbNav")}</h1>
      {task && project && (
        <Button
          className="wb-project-toggle"
          icon="layers"
          aria-expanded={showProject}
          aria-controls={id}
          onClick={() => {
            setShowProject(!showProject);
          }}
        >
          <span className="sr-only">{t("wbProjectSelect")}</span>
          <span>{project.project.name}</span>
          <span className="wb-mini-progress">
            {t("wbProgress")} · {complete}/{project.progress.total}
          </span>
        </Button>
      )}
      <div className="wb-project-controls" id={id} data-expanded={showProject}>
        <label>
          <span>{t("wbProject")}</span>
          <Select
            value={projectId}
            onChange={(event) => {
              void workspace.selectProject(event.target.value);
            }}
          >
            {index.projects.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </Select>
        </label>
        {project && (
          <>
            <label>
              <span>{t("wbPackage")}</span>
              <Select
                value={packageId}
                onChange={(event) => {
                  void workspace.selectPackage(event.target.value);
                }}
              >
                <option value="">{t("wbAllPackages")}</option>
                {project.packages.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </Select>
            </label>
            <div className="wb-progress">
              <span>
                {t("wbProgress")} · {complete}/{project.progress.total}
              </span>
              <progress
                aria-label={t("wbProgress")}
                max={Math.max(1, project.progress.total)}
                value={complete}
              />
            </div>
            <nav className="wb-role-nav" aria-label={t("wbNav")}>
              {views.map((id) => (
                <Button
                  variant="ghost"
                  key={id}
                  aria-current={view === id ? "page" : undefined}
                  onClick={() => {
                    void workspace.selectView(id);
                  }}
                >
                  {t(viewMessages[id])}
                </Button>
              ))}
            </nav>
            <span className="muted wb-actor">
              {t("wbActor", { actor: index.actor })}
            </span>
            <a
              className="button ui-button ui-button-ghost"
              href={agentHref({
                project_id: project.project.id,
                dataset_id: project.project.dataset_id,
                version_id: project.project.version_id,
                label_set_id: project.project.label_set_id,
                package_id: packageId || null,
                task_id: task?.task.id ?? null,
                ...(task
                  ? {
                      selected_kind: "production_task" as const,
                      selected_ids: [task.task.id],
                    }
                  : {}),
              })}
            >
              {t("wbAskAgent")}{" "}
              <Badge title={t("intentBetaHint")}>{t("intentBeta")}</Badge>
            </a>
          </>
        )}
        <Button
          icon="refresh"
          aria-label={t("wbRefetch")}
          title={t("wbRefetch")}
          onClick={workspace.changed}
        >
          <span>{t("wbRefetch")}</span>
        </Button>
      </div>
    </div>
  );
}
