import { renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { sample } from "../../test/evidenceFixtures";
import { dataset } from "../../test/fixtures";

import { derivePageContext } from "./pageContext";
import {
  activeDatasetId,
  SelectionContext,
  useEvidenceSelection,
} from "./viewSelection";

import type { ViewSelection } from "./viewSelection";
import type { EvidenceSample } from "../../api/types";

it("keeps selected file IDs with their version and clears conflicting, stale or deleted files", () => {
  const publish = vi.fn<(value: ViewSelection | null) => void>();
  const rows = [sample];
  const { rerender, unmount } = renderHook(
    (selected: EvidenceSample[]) => {
      useEvidenceSelection(dataset.id, rows, selected, null);
    },
    {
      initialProps: [sample],
      wrapper: ({ children }) => (
        <SelectionContext.Provider value={publish}>
          {children}
        </SelectionContext.Provider>
      ),
    },
  );
  const scope = publish.mock.calls.at(-1)?.[0];
  expect(scope).toEqual({
    page: "evidence",
    datasetId: dataset.id,
    versionId: sample.source_version,
    fileIds: [sample.asset_ref.asset_id],
  });
  const route = { page: "evidence" as const, params: new URLSearchParams() };
  expect(
    derivePageContext(route, dataset, undefined, scope).context,
  ).toMatchObject({
    selected_kind: "file",
    selected_ids: [sample.asset_ref.asset_id],
    version_id: sample.source_version,
  });
  expect(
    derivePageContext(route, { ...dataset, id: "other" }, undefined, scope)
      .unavailable,
  ).toBe(true);
  for (const files of [
    [sample, { ...sample, source_version: "old" }],
    [{ ...sample, deleted: true }],
    [{ ...sample, dataset_id: "other" }],
  ]) {
    rerender(files);
    expect(publish).toHaveBeenLastCalledWith(null);
  }
  rerender([]);
  expect(publish).toHaveBeenLastCalledWith({
    page: "evidence",
    datasetId: dataset.id,
    versionId: sample.source_version,
    fileIds: [],
  });
  unmount();
  expect(publish).toHaveBeenLastCalledWith(null);
});
it("falls back to an available dataset only when the page selection disappeared", () => {
  const datasets = [dataset, { ...dataset, id: "preferred" }];
  expect(activeDatasetId(datasets, "gone", "preferred", dataset.id)).toBe(
    "preferred",
  );
  expect(activeDatasetId(datasets, dataset.id, "preferred", "gone")).toBe(
    dataset.id,
  );
  expect(activeDatasetId([], "gone", "preferred", dataset.id)).toBe("");
});
