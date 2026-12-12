import { ApiError } from "../../../api/client";
import {
  executeProduction,
  mutateProduction,
  prepareProduction,
} from "../actions";

import type { AnnotationRecord, SaveRequest } from "./types";
import type { TaskWorkbench } from "../../../api/production";

/** An advanced head is never a new write target. Only replay a committed operation. */
export async function saveRevision(
  task: TaskWorkbench,
  annotation: AnnotationRecord,
  previousRevisionId: string | null,
  request: SaveRequest | undefined,
  conflictMessage: string,
) {
  const values = {
    task_id: task.task.id,
    previous_revision_id: previousRevisionId,
    annotation,
    ...(request && { request_id: request.id }),
  };
  if ((task.task.latest_revision_id ?? null) === previousRevisionId)
    return mutateProduction("save_revision", values);

  if (!request?.retry) throw new ApiError(409, conflictMessage);
  const plan = await prepareProduction("save_revision", values);
  if (plan.status !== "EXECUTED" || plan.external || !plan.reversible)
    throw new ApiError(409, conflictMessage);
  return executeProduction(plan);
}

export function replayParent(task: TaskWorkbench, actor: string) {
  const head = task.revisions.find(
    (item) => item.id === task.task.latest_revision_id,
  );
  if (
    head?.source === "human" &&
    head.actor === actor &&
    head.annotation.annotator_id === actor
  )
    return head.previous_revision_id ?? null;
  return undefined;
}
