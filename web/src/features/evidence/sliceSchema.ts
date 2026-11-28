import { initialFilters } from "./query";

import type { EvidenceFilters } from "./query";

export const MAX_SLICES = 50;
export const MAX_NAME_LENGTH = 80;
export const MAX_IMPORT_BYTES = 64 * 1024;

export type SavedSlice = {
  schemaVersion: 1;
  datasetId: string;
  name: string;
  filters: EvidenceFilters;
};

export type SliceErrorCode =
  | "invalidJson"
  | "invalidFormat"
  | "invalidVersion"
  | "wrongDataset"
  | "invalidName"
  | "invalidFilters"
  | "invalidRange"
  | "tooLarge"
  | "duplicateName"
  | "limitReached"
  | "missingSlice"
  | "storageCorrupt"
  | "storageDenied"
  | "storageFull";

export class SliceError extends Error {
  constructor(readonly code: SliceErrorCode) {
    super(code);
  }
}

function hasExactKeys(
  value: unknown,
  keys: string[],
): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.keys(value).length === keys.length &&
    keys.every((key) => Object.hasOwn(value, key))
  );
}

// In Unicode mode a surrogate pair matches its scalar, leaving only unpaired halves.
function isText(value: unknown): value is string {
  return typeof value === "string" && !/[\uD800-\uDFFF]/u.test(value);
}

function choice<const T extends string>(
  value: unknown,
  options: readonly T[],
): T {
  const match = options.find((option) => option === value);
  if (match === undefined) throw new SliceError("invalidFilters");
  return match;
}

const presence = ["present", "absent", "unknown"] as const;
const splits = ["", "train", "val", "test"] as const;

function readFilters(value: unknown): EvidenceFilters {
  if (
    !hasExactKeys(value, Object.keys(initialFilters)) ||
    !isText(value.concept) ||
    !isText(value.scene)
  )
    throw new SliceError("invalidFilters");
  const { qualityMin, qualityMax } = value;
  if (
    typeof qualityMin !== "number" ||
    !Number.isFinite(qualityMin) ||
    typeof qualityMax !== "number" ||
    !Number.isFinite(qualityMax) ||
    qualityMin < 0 ||
    qualityMax > 100 ||
    qualityMin > qualityMax
  )
    throw new SliceError("invalidRange");
  return {
    concept: value.concept,
    presence: choice(value.presence, presence),
    scene: value.scene,
    sceneState: choice(value.sceneState, presence),
    gap: choice(value.gap, ["", "missing", "present", "unknown"]),
    near: choice(value.near, splits),
    split: choice(value.split, splits),
    qualityMin,
    qualityMax,
    sort: choice(value.sort, ["review", "filename", "quality"]),
  };
}

function checkSize(text: string) {
  if (
    text.length > MAX_IMPORT_BYTES ||
    new TextEncoder().encode(text).byteLength > MAX_IMPORT_BYTES
  )
    throw new SliceError("tooLarge");
}

export function validateSlice(value: unknown, datasetId: string): SavedSlice {
  if (!hasExactKeys(value, ["schemaVersion", "datasetId", "name", "filters"]))
    throw new SliceError("invalidFormat");
  if (value.schemaVersion !== 1) throw new SliceError("invalidVersion");
  if (value.datasetId !== datasetId) throw new SliceError("wrongDataset");
  const name = value.name;
  if (
    !isText(name) ||
    !name.trim() ||
    Array.from(name).length > MAX_NAME_LENGTH
  )
    throw new SliceError("invalidName");
  const slice: SavedSlice = {
    schemaVersion: 1,
    datasetId,
    name,
    filters: readFilters(value.filters),
  };
  // A stored recipe must always fit through the import path when exported.
  checkSize(JSON.stringify(slice));
  return slice;
}

export function parseSlice(text: string, datasetId: string): SavedSlice {
  checkSize(text);
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    throw new SliceError("invalidJson");
  }
  return validateSlice(value, datasetId);
}

export function exportSlice(slice: SavedSlice): string {
  return JSON.stringify(validateSlice(slice, slice.datasetId));
}
