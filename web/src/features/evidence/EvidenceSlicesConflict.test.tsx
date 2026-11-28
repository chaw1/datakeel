import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { EvidenceSlices } from "./EvidenceSlices";
import { exampleFilters, initialFilters } from "./query";
import { deleteSlice, readSlices, saveSlice } from "./sliceStore";

it.each([
  ["Rename", "Save name"],
  ["Delete", "Delete slice"],
])(
  "keeps a replacement recipe when a stale %s is confirmed",
  async (action, confirm) => {
    const user = userEvent.setup();
    const datasetId = "fixture:conflict";
    const name = "Shared query";
    saveSlice(datasetId, name, initialFilters);
    const onLoad = vi.fn();
    render(
      <EvidenceSlices
        datasetId={datasetId}
        filters={initialFilters}
        onLoad={onLoad}
      />,
    );
    const button = (label: string) =>
      screen.getByRole("button", { name: label });
    await user.click(button("Saved slices"));
    await user.click(button(action));
    if (action === "Rename") {
      await user.clear(screen.getByRole("textbox", { name: "Slice name" }));
      await user.keyboard("Revised name");
    }

    // The other tab finishes its write just before this tab acquires the lock.
    const request = vi.fn((_key: string, write: () => unknown) => {
      deleteSlice(datasetId, name);
      saveSlice(datasetId, name, exampleFilters);
      return Promise.resolve(write());
    });
    vi.stubGlobal("navigator", { locks: { request } });
    await user.click(button(confirm));

    expect(
      await screen.findByRole("alert", { name: "Saved slice error" }),
    ).toHaveTextContent("Select a slice again");
    expect(request).toHaveBeenCalledOnce();
    expect(readSlices(datasetId)).toEqual([
      { schemaVersion: 1, datasetId, name, filters: exampleFilters },
    ]);
    expect(screen.queryByRole("form")).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Saved slice" })).toHaveFocus();
    expect(onLoad).not.toHaveBeenCalled();
  },
);
