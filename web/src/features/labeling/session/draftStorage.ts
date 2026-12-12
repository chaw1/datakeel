import { sameAnnotation } from "./history";

import type {
  AnnotationRecord,
  SavedAnnotation,
  SessionOptions,
} from "./types";

interface DurableDraft {
  version: 1;
  requestId?: string;
  conflict?: boolean;
  base: SavedAnnotation;
  annotation: AnnotationRecord;
}

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function annotation(value: unknown, identity: AnnotationRecord) {
  return (
    record(value) &&
    value.sample_id === identity.sample_id &&
    value.annotator_id === identity.annotator_id
  );
}

function isDraft(
  value: unknown,
  identity: AnnotationRecord,
): value is DurableDraft {
  return (
    record(value) &&
    value.version === 1 &&
    record(value.base) &&
    (value.base.revisionId === null ||
      typeof value.base.revisionId === "string") &&
    annotation(value.base.annotation, identity) &&
    annotation(value.annotation, identity)
  );
}

export function draftKey(key: string) {
  return `datakeel.annotation-draft:${key}`;
}

export function readDraft({ key, initial, replayParent }: SessionOptions) {
  const stored = localStorage.getItem(draftKey(key));
  if (stored === null) return null;
  const value: unknown = JSON.parse(stored);
  if (!isDraft(value, initial.annotation))
    throw new Error("Invalid local annotation draft");
  if (sameAnnotation(value.annotation, value.base.annotation)) return null;
  const requestId =
    typeof value.requestId === "string" &&
    /^[0-9a-f-]{36}$/i.test(value.requestId)
      ? value.requestId
      : undefined;
  const changed = value.base.revisionId !== initial.revisionId;
  const conflict =
    value.conflict === true ||
    (changed && (!requestId || replayParent !== value.base.revisionId));
  return { ...value, requestId, conflict };
}

export function writeDraft(
  key: string,
  base: SavedAnnotation,
  annotation: AnnotationRecord,
  requestId: string | undefined,
  conflict: boolean,
) {
  if (sameAnnotation(annotation, base.annotation)) {
    localStorage.removeItem(draftKey(key));
    return;
  }
  const draft: DurableDraft = {
    version: 1,
    base,
    annotation,
    requestId,
    conflict,
  };
  localStorage.setItem(draftKey(key), JSON.stringify(draft));
}
