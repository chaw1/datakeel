import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";

import { dataset, file, version } from "../../../test/fixtures";

import EpisodeEvidence from "./EpisodeEvidence";

import type { Witness, WitnessReport } from "./witness";

const media = { ...file, modality: "video" };
const versions = [{ ...version, manifest: [media] }];
const unknown: Witness = {
  asset_id: file.id,
  source_id: file.id,
  id: "event",
  pair_id: null,
  track_id: "camera",
  clock_kind: "unknown",
  status: "unknown",
  start_tick: null,
  end_tick: null,
  ticks_per_second: null,
};

function local(witnesses: Witness[], complete = true): WitnessReport {
  return {
    schema_version: "episode-witness-v1",
    dataset_id: dataset.id,
    source_version: version.id,
    complete,
    witnesses,
  };
}

function Review({
  initial = null,
  assetId = file.id,
}: {
  initial?: WitnessReport | null;
  assetId?: string;
}) {
  const [report, setReport] = useState(initial);
  return (
    <EpisodeEvidence
      datasetId={dataset.id}
      assetId={assetId}
      versions={versions}
      report={report}
      onReportChange={setReport}
    />
  );
}

function activeRow(grid: HTMLElement) {
  return document.getElementById(
    grid.getAttribute("aria-activedescendant") ?? "",
  );
}

it("keeps 10,000 source events keyboard-accessible in a bounded window, including after scrolling the active row away", () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const events = Array.from({ length: 10_000 }, (_, i) => ({
    ...unknown,
    id: `w${String(i)}`,
  }));
  render(<Review initial={local(events, false)} />);
  expect(screen.getByText(/partial coverage/i)).toBeInTheDocument();
  const grid = screen.getByRole("grid");
  const rowNumbers = () =>
    within(grid)
      .getAllByRole("row")
      .map((row) => Number(row.getAttribute("aria-rowindex")));
  expect(screen.getByRole("grid")).toHaveAttribute("aria-rowcount", "10000");
  expect(rowNumbers().length).toBeLessThanOrEqual(100);
  expect(activeRow(grid)).toHaveAttribute("aria-rowindex", "1");
  expect(document.querySelector("[data-episode-detail]")).toBeNull();
  grid.focus();
  fireEvent.keyDown(grid, { key: "End" });
  expect(activeRow(grid)).toHaveAttribute("aria-rowindex", "10000");
  expect(rowNumbers()).toEqual(rowNumbers().sort((a, b) => a - b));
  expect(rowNumbers().length).toBeLessThanOrEqual(100);
  fireEvent.keyDown(grid, { key: "Enter" });
  expect(document.querySelector("[data-episode-detail]")).toHaveAttribute(
    "data-episode-detail",
    "w9999",
  );
  expect(grid).toHaveFocus();
  fireEvent.scroll(grid, { target: { scrollTop: 7200 } });
  expect(activeRow(grid)).toHaveAttribute("aria-rowindex", "101");
  fireEvent.keyDown(grid, { key: "ArrowDown" });
  expect(activeRow(grid)).toHaveAttribute("aria-rowindex", "102");
  expect(grid).toHaveFocus();
  expect(document.querySelector("[data-episode-detail]")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});

it("reads the local file explicitly, follows a proven paired track, and exposes its source interval", async () => {
  const user = userEvent.setup();
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const timed: Witness = {
    ...unknown,
    clock_kind: "container",
    status: "overlap",
    pair_id: "match",
    start_tick: "9007199254740993",
    end_tick: "9007199254740994",
    ticks_per_second: "1000000000",
  };
  render(<Review />);
  const input = screen.getByLabelText("Open local witness JSON");
  const fixture = local([timed, { ...timed, id: "mate", track_id: "audio" }]);
  await user.upload(
    input,
    new File([JSON.stringify(fixture)], "local.json", {
      type: "application/json",
    }),
  );
  const grid = await screen.findByRole("grid");
  expect(screen.getByText("Unverified local source")).toBeVisible();
  grid.focus();
  fireEvent.keyDown(grid, { key: "ArrowRight" });
  const detail = document.querySelector<HTMLElement>("[data-episode-detail]");
  expect(detail).toHaveAttribute("data-episode-detail", "mate");
  if (!detail) throw new Error("missing witness detail");
  expect(
    within(detail).getAllByText("[9007199254740993, 9007199254740994)"),
  ).toHaveLength(2);
  await user.click(screen.getByRole("button", { name: "Close local file" }));
  expect(screen.queryByRole("grid")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});

it("rechecks the report against the selected asset, suppressing all event details when identity changes", () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const { rerender } = render(<Review initial={local([unknown])} />);
  const grid = screen.getByRole("grid");
  fireEvent.keyDown(grid, { key: "Enter" });
  expect(document.querySelector("[data-episode-detail]")).toBeInTheDocument();
  rerender(<Review initial={local([unknown])} assetId="different-id" />);
  expect(screen.getByRole("alert")).toHaveTextContent(/does not match/);
  expect(document.querySelector("[data-episode-detail]")).toBeNull();
  expect(screen.queryByRole("grid")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});

it("drops an earlier file read if a second selection finishes first", async () => {
  const readers: FileReader[] = [];
  class DeferredReader {
    readAsArrayBuffer() {
      readers.push(this as unknown as FileReader);
    }
  }
  vi.stubGlobal("FileReader", DeferredReader);
  render(<Review />);
  const input = screen.getByLabelText("Open local witness JSON");
  for (const name of ["older.json", "newer.json"]) {
    fireEvent.change(input, { target: { files: [new File(["{}"], name)] } });
  }
  const finish = (index: number, id: string) => {
    const reader = readers.at(index);
    if (!reader) throw new Error("missing reader");
    const text = JSON.stringify(local([{ ...unknown, id }]));
    Object.defineProperty(reader, "result", {
      value: new TextEncoder().encode(text).buffer,
    });
    reader.onload?.call(
      reader,
      new ProgressEvent("load") as ProgressEvent<FileReader>,
    );
  };
  finish(1, "current");
  await waitFor(() => {
    expect(
      document.querySelector("[data-episode-row=current]"),
    ).toBeInTheDocument();
  });
  finish(0, "stale");
  await Promise.resolve();
  expect(document.querySelector("[data-episode-row=stale]")).toBeNull();
  expect(
    document.querySelector("[data-episode-row=current]"),
  ).toBeInTheDocument();
});
