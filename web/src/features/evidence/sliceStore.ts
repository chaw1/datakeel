import {
  MAX_SLICES,
  parseSlice,
  SliceError,
  validateSlice,
} from "./sliceSchema";

import type { EvidenceFilters } from "./query";
import type { SavedSlice } from "./sliceSchema";

export function sliceStorageKey(datasetId: string) {
  return `datakeel.evidence.slices:${datasetId}`;
}

function storageAccess<T>(operation: (storage: Storage) => T): T {
  try {
    return operation(window.localStorage);
  } catch (error) {
    if (error instanceof DOMException && error.name === "QuotaExceededError")
      throw new SliceError("storageFull");
    throw new SliceError("storageDenied");
  }
}

export function readSlices(datasetId: string): SavedSlice[] {
  const data = storageAccess((storage) =>
    storage.getItem(sliceStorageKey(datasetId)),
  );
  if (data === null) return [];
  try {
    const stored: unknown = JSON.parse(data);
    if (!Array.isArray(stored) || stored.length > MAX_SLICES)
      throw new SliceError("storageCorrupt");
    const slices = stored.map((item: unknown) =>
      validateSlice(item, datasetId),
    );
    if (new Set(slices.map((item) => item.name)).size !== slices.length)
      throw new SliceError("storageCorrupt");
    return slices;
  } catch {
    throw new SliceError("storageCorrupt");
  }
}

function writeSlices(datasetId: string, slices: SavedSlice[]) {
  const key = sliceStorageKey(datasetId);
  storageAccess((storage) => {
    if (slices.length) storage.setItem(key, JSON.stringify(slices));
    else storage.removeItem(key);
  });
  return slices;
}

function addSlice(slice: SavedSlice) {
  const slices = readSlices(slice.datasetId);
  if (slices.some((item) => item.name === slice.name))
    throw new SliceError("duplicateName");
  if (slices.length >= MAX_SLICES) throw new SliceError("limitReached");
  return writeSlices(slice.datasetId, [...slices, slice]);
}

export function saveSlice(
  datasetId: string,
  name: string,
  filters: EvidenceFilters,
) {
  return addSlice(
    validateSlice({ schemaVersion: 1, datasetId, name, filters }, datasetId),
  );
}

export function importSlice(datasetId: string, text: string) {
  return addSlice(parseSlice(text, datasetId));
}

function findSlice(slices: SavedSlice[], name: string) {
  const index = slices.findIndex((item) => item.name === name);
  if (index === -1) throw new SliceError("missingSlice");
  return index;
}

export function renameSlice(
  datasetId: string,
  oldName: string,
  newName: string,
) {
  const slices = readSlices(datasetId);
  const index = findSlice(slices, oldName);
  if (oldName === newName) return slices;
  if (slices.some((item) => item.name === newName))
    throw new SliceError("duplicateName");
  slices[index] = validateSlice({ ...slices[index], name: newName }, datasetId);
  return writeSlices(datasetId, slices);
}

export function deleteSlice(datasetId: string, name: string) {
  const slices = readSlices(datasetId);
  slices.splice(findSlice(slices, name), 1);
  return writeSlices(datasetId, slices);
}

export function resetCorruptSlices(datasetId: string) {
  try {
    // Another tab might have already repaired the collection.
    return readSlices(datasetId);
  } catch (error) {
    if (!(error instanceof SliceError && error.code === "storageCorrupt"))
      throw error;
    return writeSlices(datasetId, []);
  }
}

export async function withSliceLock<T>(
  datasetId: string,
  action: () => T,
): Promise<T> {
  try {
    // The lock covers the complete read/validate/replace transaction across tabs.
    if (typeof navigator.locks !== "undefined")
      return await navigator.locks.request(sliceStorageKey(datasetId), action);
    return action();
  } catch (error) {
    if (error instanceof SliceError) throw error;
    throw new SliceError("storageDenied");
  }
}
