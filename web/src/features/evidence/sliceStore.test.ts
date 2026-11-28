import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { exampleFilters, initialFilters } from "./query";
import { exportSlice, MAX_SLICES } from "./sliceSchema";
import {
  deleteSlice,
  importSlice,
  readSlices,
  renameSlice,
  resetCorruptSlices,
  saveSlice,
  sliceStorageKey,
  withSliceLock,
} from "./sliceStore";

const datasetId = "fixture:A";
const key = sliceStorageKey(datasetId);

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("saves, renames, exports and imports by name while keeping datasets separate", () => {
  const name = "🪷実験";
  const [saved] = saveSlice(datasetId, name, initialFilters);
  saveSlice("fixture:B", name, exampleFilters);
  const [renamed] = renameSlice(datasetId, name, "🌱");
  expect(renamed).toEqual({ ...saved, name: "🌱" });
  const exported = exportSlice(renamed);
  expect(deleteSlice(datasetId, renamed.name)).toEqual([]);
  expect(importSlice(datasetId, exported)).toEqual([renamed]);
  expect(readSlices(datasetId)).toEqual([renamed]);
  expect(readSlices("fixture:B")).toHaveLength(1);
  expect(() => importSlice("fixture:B", exported)).toThrow("wrongDataset");
});

it("enforces name uniqueness and capacity without replacing existing filters", () => {
  const [first] = saveSlice(datasetId, "0", exampleFilters);
  for (let i = 1; i < MAX_SLICES; i += 1)
    saveSlice(datasetId, String(i), initialFilters);
  const raw = localStorage.getItem(key);
  expect(() => saveSlice(datasetId, "new", initialFilters)).toThrow(
    "limitReached",
  );
  expect(() => saveSlice(datasetId, "0", initialFilters)).toThrow(
    "duplicateName",
  );
  expect(() => importSlice(datasetId, exportSlice(first))).toThrow(
    "duplicateName",
  );
  expect(() => renameSlice(datasetId, "1", "0")).toThrow("duplicateName");
  expect(localStorage.getItem(key)).toBe(raw);
  expect(renameSlice(datasetId, "0", "new")).toHaveLength(MAX_SLICES);
  deleteSlice(datasetId, "1");
  expect(saveSlice(datasetId, "1", initialFilters)).toHaveLength(MAX_SLICES);
});

it("retains the collection byte for byte on invalid mutation or missing name", () => {
  saveSlice(datasetId, "first", initialFilters);
  const raw = localStorage.getItem(key);
  expect(() =>
    saveSlice(datasetId, "bad", { ...initialFilters, qualityMax: -1 }),
  ).toThrow("invalidRange");
  expect(() => renameSlice(datasetId, "first", "")).toThrow("invalidName");
  expect(() => renameSlice(datasetId, "missing", "next")).toThrow(
    "missingSlice",
  );
  expect(() => deleteSlice(datasetId, "missing")).toThrow("missingSlice");
  expect(() => importSlice(datasetId, "{}")).toThrow("invalidFormat");
  expect(localStorage.getItem(key)).toBe(raw);
});

it.each(["", "{", "null", "{}", "[{}]"])(
  "preserves malformed local data until explicit reset: %j",
  (raw) => {
    saveSlice("fixture:B", "safe", initialFilters);
    localStorage.setItem(key, raw);
    expect(() => readSlices(datasetId)).toThrow("storageCorrupt");
    expect(() => saveSlice(datasetId, "new", initialFilters)).toThrow(
      "storageCorrupt",
    );
    expect(localStorage.getItem(key)).toBe(raw);
    expect(resetCorruptSlices(datasetId)).toEqual([]);
    expect(localStorage.getItem(key)).toBeNull();
    expect(readSlices("fixture:B")).toHaveLength(1);
  },
);

it("rejects duplicate, over-capacity, wrong-dataset, or non-recipe stored data", () => {
  const [first] = saveSlice(datasetId, "first", initialFilters);
  for (const invalid of [
    [first, first],
    Array.from({ length: MAX_SLICES + 1 }, (_, i) => ({
      ...first,
      name: String(i),
    })),
    [{ ...first, datasetId: "fixture:B" }],
    [{ ...first, samples: [] }],
    [{ ...first, filters: { ...initialFilters, receipts: [] } }],
  ]) {
    const raw = JSON.stringify(invalid);
    localStorage.setItem(key, raw);
    expect(() => readSlices(datasetId)).toThrow("storageCorrupt");
    expect(localStorage.getItem(key)).toBe(raw);
  }
});

it("never clears a repaired collection on a stale reset", () => {
  const items = saveSlice(datasetId, "recovered", exampleFilters);
  expect(resetCorruptSlices(datasetId)).toEqual(items);
  expect(readSlices(datasetId)).toEqual(items);
});

it("treats access to the storage getter itself as fallible", () => {
  vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
    throw new DOMException("denied", "SecurityError");
  });
  expect(() => readSlices(datasetId)).toThrow("storageDenied");
  expect(() => resetCorruptSlices(datasetId)).toThrow("storageDenied");
});

it("reports quota failures without changing the saved list or filter object", () => {
  saveSlice(datasetId, "existing", exampleFilters);
  const raw = localStorage.getItem(key);
  const live = Object.freeze({ ...initialFilters, scene: "夜景" });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("full", "QuotaExceededError");
  });
  expect(() => saveSlice(datasetId, "new", live)).toThrow("storageFull");
  expect(localStorage.getItem(key)).toBe(raw);
  expect(live.scene).toBe("夜景");
});

it("requests an origin-local lock per dataset when available", async () => {
  const request = vi.fn((_key: string, action: () => unknown) =>
    Promise.resolve(action()),
  );
  vi.stubGlobal("navigator", { locks: { request } });
  await withSliceLock(datasetId, () =>
    saveSlice(datasetId, "new", initialFilters),
  );
  expect(request).toHaveBeenCalledWith(key, expect.any(Function));
  await expect(
    withSliceLock(datasetId, () => saveSlice(datasetId, "new", initialFilters)),
  ).rejects.toThrow("duplicateName");
});

it("re-reads prior tab changes during mutation if Web Locks are unavailable", async () => {
  vi.stubGlobal("navigator", {});
  saveSlice(datasetId, "from other tab", initialFilters);
  await withSliceLock(datasetId, () =>
    saveSlice(datasetId, "mine", exampleFilters),
  );
  expect(readSlices(datasetId).map(({ name }) => name)).toEqual([
    "from other tab",
    "mine",
  ]);
});
