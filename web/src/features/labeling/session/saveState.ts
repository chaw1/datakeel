import { ApiError } from "../../../api/client";

import type { AnnotationRecord, SessionSnapshot } from "./types";

export function message(reason: unknown) {
  return reason instanceof Error ? reason.message : String(reason);
}

export function retryable(reason: unknown) {
  return (
    reason instanceof TypeError ||
    (reason instanceof ApiError &&
      [408, 429, 502, 503, 504].includes(reason.status))
  );
}

export function initialSnapshot(
  annotation: AnnotationRecord,
  revisionId: string | null,
): SessionSnapshot {
  return {
    annotation,
    revisionId,
    status: "saved",
    dirty: false,
    canUndo: false,
    canRedo: false,
    error: "",
    storageError: "",
  };
}
