import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { stateMessages } from "./model";

import type { ProductionTask, WorkbenchSampleName } from "../../api/production";

const tone = {
  approved: "ok",
  finalized: "ok",
  pending: "neutral",
  in_progress: "accent",
  submitted: "accent",
  in_review: "warn",
} as const;

export function TaskList({
  filtered = false,
  disabled = false,
  tasks,
  samples = [],
  risks,
  onOpen,
}: {
  filtered?: boolean;
  disabled?: boolean;
  tasks: ProductionTask[];
  samples?: readonly WorkbenchSampleName[];
  risks: {
    task_id: string;
    prelabel_difference?: number | null;
    model_confidence?: number | null;
  }[];
  onOpen: (task: ProductionTask) => void;
}) {
  const { t } = useI18n();
  const names = new Map(samples.map((item) => [item.task_id, item]));
  if (!tasks.length)
    return (
      <p role="status" className="empty-state">
        {t(filtered ? "wbFilteredEmpty" : "wbNoTasks")}
      </p>
    );
  const scores = new Map(risks.map((risk) => [risk.task_id, risk]));
  return (
    <div className="table-wrap">
      <table className="wb-task-table" aria-label={t("wbMyTasks")}>
        <thead>
          <tr>
            <th>{t("wbSample")}</th>
            <th>{t("wbState")}</th>
            <th>{t("wbRound")}</th>
            <th>{t("wbConfidence")}</th>
            <th>{t("wbDifference")}</th>
          </tr>
        </thead>
        <tbody>
          {tasks.map((task) => {
            const sample = names.get(task.id);
            const name = sample?.name ?? t("wbUnnamedSample");
            const score = scores.get(task.id);
            const confidence = score?.model_confidence ?? task.confidence;
            const difference = score?.prelabel_difference;
            return (
              <tr key={task.id}>
                <td>
                  <button
                    type="button"
                    disabled={disabled}
                    className="text-button"
                    title={sample?.path ?? name}
                    data-task-id={task.id}
                    aria-label={t("wbOpenTask", { id: name })}
                    onClick={() => {
                      onOpen(task);
                    }}
                  >
                    {name}
                  </button>
                </td>
                <td>
                  <Badge tone={tone[task.state]}>
                    {t(stateMessages[task.state])}
                  </Badge>
                </td>
                <td>{task.round}</td>
                <td>
                  {confidence == null
                    ? "—"
                    : `${String(Math.round(confidence * 100))}%`}
                </td>
                <td>
                  {difference == null
                    ? "—"
                    : `${String(Math.round(difference * 100))}%`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
