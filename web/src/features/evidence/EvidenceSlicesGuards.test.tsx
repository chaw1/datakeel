import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { actionPlan } from "../../test/actionFixtures";
import { evidenceResult, sample } from "../../test/evidenceFixtures";
import { vectorGap, vectorResult } from "../../test/vectorFixtures";

import { EvidenceExplorer } from "./EvidenceExplorer";
import { exampleFilters } from "./query";
import { saveSlice } from "./sliceStore";

const button = (name: string) => screen.getByRole("button", { name });
const checkedSample = () =>
  screen.getByRole("checkbox", { name: `Select ${sample.filename}` });

async function openSaved(user: ReturnType<typeof userEvent.setup>) {
  saveSlice(sample.dataset_id, "Review", exampleFilters);
  render(
    <EvidenceExplorer
      datasetId={sample.dataset_id}
      onDataChanged={vi.fn()}
      onOpenReceipt={vi.fn()}
    />,
  );
  await user.click(button("Saved slices"));
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Saved slice" }),
    "Review",
  );
}

it("ignores a versioned selection read started before loading a slice", async () => {
  let resolveAsset: (response: Response) => void = () => {
    throw new Error("Expected an outstanding asset read");
  };
  const fetch = vi.fn((path: string) => {
    if (path.startsWith("/api/evidence/assets/"))
      return new Promise<Response>((resolve) => {
        resolveAsset = resolve;
      });
    return Promise.resolve(
      Response.json(
        path.endsWith("/vector/query") ? vectorResult : evidenceResult,
      ),
    );
  });
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  await openSaved(user);
  await user.click(screen.getByText("Vector evidence"));
  await user.type(screen.getByLabelText("Task run ID"), "run-1");
  await user.click(button("Query run / restart pages"));
  await user.click(
    await screen.findByRole("button", { name: "Add gap to current selection" }),
  );
  fetch.mockClear();
  await user.click(button("Load slice"));
  await act(async () => {
    resolveAsset(Response.json({ ...sample, assertions: [vectorGap] }));
    await Promise.resolve();
  });
  expect(screen.queryByText("1 selected")).not.toBeInTheDocument();
  expect(checkedSample()).not.toBeChecked();
  expect(
    screen.queryByRole("button", { name: "Create version" }),
  ).not.toBeInTheDocument();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([
    "/api/evidence/query",
  ]);
});

it("keeps a prepared deletion at its approval step when loading a slice", async () => {
  const user = userEvent.setup();
  const fetch = vi.fn((path: string) =>
    Promise.resolve(
      Response.json(path.endsWith("/prepare") ? actionPlan : evidenceResult),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  await openSaved(user);
  await user.click(checkedSample());
  await user.click(button("Delete selection"));
  await screen.findByRole("button", { name: "Approve and delete files" });
  fetch.mockClear();
  await user.click(button("Load slice"));
  expect(checkedSample()).not.toBeChecked();
  expect(
    screen.queryByRole("button", { name: "Delete selection" }),
  ).not.toBeInTheDocument();
  expect(button("Approve and delete files")).toBeVisible();
  expect(fetch.mock.calls.map(([path]) => path)).toEqual([
    "/api/evidence/query",
  ]);
});
