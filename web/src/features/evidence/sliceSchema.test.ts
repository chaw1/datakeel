import { expect, it } from "vitest";

import { evidenceQuery, initialFilters } from "./query";
import {
  exportSlice,
  MAX_IMPORT_BYTES,
  MAX_NAME_LENGTH,
  parseSlice,
  validateSlice,
} from "./sliceSchema";

import type { SavedSlice } from "./sliceSchema";

const recipe: SavedSlice = {
  schemaVersion: 1,
  datasetId: "fixture",
  name: "  雨天 🌦️ / e\u0301  ",
  filters: {
    concept: "骑车的人",
    presence: "unknown",
    scene: "通勤 🌧",
    sceneState: "absent",
    gap: "missing",
    near: "test",
    split: "val",
    qualityMin: 20.25,
    qualityMax: 75.5,
    sort: "quality",
  },
};

it("round-trips the exact recipe and regenerates the same first-page query", () => {
  const imported = parseSlice(exportSlice(recipe), recipe.datasetId);
  expect(imported).toEqual(recipe);
  expect(evidenceQuery(imported.datasetId, imported.filters, null)).toEqual(
    evidenceQuery(recipe.datasetId, recipe.filters, null),
  );
});

it.each([
  ["malformed JSON", "{", "invalidJson"],
  ["null", "null", "invalidFormat"],
  ["collection", "[]", "invalidFormat"],
  ["missing property", JSON.stringify({ name: recipe.name }), "invalidFormat"],
  [
    "unknown property",
    JSON.stringify({ ...recipe, grants: [] }),
    "invalidFormat",
  ],
  [
    "other version",
    JSON.stringify({ ...recipe, schemaVersion: 2 }),
    "invalidVersion",
  ],
  [
    "string version",
    JSON.stringify({ ...recipe, schemaVersion: "1" }),
    "invalidVersion",
  ],
  [
    "other dataset",
    JSON.stringify({ ...recipe, datasetId: "other" }),
    "wrongDataset",
  ],
  ["blank name", JSON.stringify({ ...recipe, name: "   " }), "invalidName"],
  [
    "invalid name type",
    JSON.stringify({ ...recipe, name: null }),
    "invalidName",
  ],
])("rejects %s", (_label, text, reason) => {
  expect(() => parseSlice(text, recipe.datasetId)).toThrow(reason);
});

it.each([
  ["concept", 1],
  ["scene", false],
  ["presence", "missing"],
  ["sceneState", "none"],
  ["gap", "absent"],
  ["split", "unknown"],
  ["near", "training"],
  ["sort", "asset"],
  ["selections", []],
  ["__proto__", "test"],
  ["constructor", "test"],
])("rejects extra fields and invalid values for %s", (key, value) => {
  const filters = { ...initialFilters, [key]: value };
  expect(() => validateSlice({ ...recipe, filters }, recipe.datasetId)).toThrow(
    "invalidFilters",
  );
});

it("requires every filter, including the states of inactive predicates", () => {
  const { sceneState, ...filters } = initialFilters;
  expect(sceneState).toBe("present");
  expect(() => validateSlice({ ...recipe, filters }, recipe.datasetId)).toThrow(
    "invalidFilters",
  );
});

it.each([
  [-1, 50],
  [0, 101],
  [1.5, 1],
  [NaN, 100],
  [0, Infinity],
  ["0", 100],
])("rejects invalid quality interval %s to %s", (qualityMin, qualityMax) => {
  expect(() =>
    validateSlice(
      {
        ...recipe,
        filters: { ...recipe.filters, qualityMin, qualityMax },
      },
      recipe.datasetId,
    ),
  ).toThrow("invalidRange");
});

it("allows matching decimal quality bounds", () => {
  const filters = { ...recipe.filters, qualityMin: 23.25, qualityMax: 23.25 };
  expect(
    validateSlice({ ...recipe, filters }, recipe.datasetId).filters,
  ).toEqual(filters);
});

it("counts Unicode code points in names and rejects unpaired surrogate halves", () => {
  const name = "🚲".repeat(MAX_NAME_LENGTH);
  expect(validateSlice({ ...recipe, name }, recipe.datasetId).name).toBe(name);
  expect(() =>
    validateSlice({ ...recipe, name: name + "🚲" }, recipe.datasetId),
  ).toThrow("invalidName");
  expect(() =>
    validateSlice({ ...recipe, name: "\uD800" }, recipe.datasetId),
  ).toThrow("invalidName");
});

it("measures the entire input in UTF-8 bytes, including whitespace", () => {
  const text = exportSlice(recipe);
  const extra = " ".repeat(
    MAX_IMPORT_BYTES - new TextEncoder().encode(text).byteLength,
  );
  expect(parseSlice(text + extra, recipe.datasetId)).toEqual(recipe);
  expect(() => parseSlice(text + extra + " ", recipe.datasetId)).toThrow(
    "tooLarge",
  );
});

it("accepts a compact recipe at the limit and can re-import its export", () => {
  const base = { ...recipe, filters: { ...recipe.filters, scene: "" } };
  const remaining =
    MAX_IMPORT_BYTES - new TextEncoder().encode(exportSlice(base)).byteLength;
  const scene =
    "日".repeat(Math.floor(remaining / 3)) + "x".repeat(remaining % 3);
  const full = { ...base, filters: { ...base.filters, scene } };
  const text = exportSlice(full);
  expect(new TextEncoder().encode(text).byteLength).toBe(MAX_IMPORT_BYTES);
  expect(parseSlice(text, recipe.datasetId)).toEqual(full);
  expect(() =>
    exportSlice({ ...base, filters: { ...base.filters, scene: scene + "日" } }),
  ).toThrow("tooLarge");
});
