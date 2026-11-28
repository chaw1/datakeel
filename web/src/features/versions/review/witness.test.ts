import { expect, it, vi } from "vitest";

import { file, version } from "../../../test/fixtures";

import { readWitnessFile, scopeWitnesses } from "./witness";
import { MAX_WITNESS_BYTES } from "./witnessSchema";

import type { FileItem } from "../../../api/types";

const video = { ...file, id: "a", modality: "video" };
const snapshot = { ...version, id: "v", manifest: [video] };
const row = {
  id: "left",
  pair_id: "p",
  asset_id: "a",
  source_id: "a",
  track_id: "cam",
  clock_kind: "container",
  start_tick: "10",
  end_tick: "11",
  ticks_per_second: "1",
  status: "overlap",
};

function document(rows: unknown[] = [row, { ...row, id: "right" }]) {
  return {
    schema_version: "episode-witness-v1",
    dataset_id: "d",
    source_version: "v",
    complete: true,
    witnesses: rows,
  };
}

function read(value: unknown) {
  return readWitnessFile(new File([JSON.stringify(value)], "episode.json"));
}

async function scoped(rows: unknown[], manifest: FileItem[] = [video]) {
  return scopeWitnesses(
    await read(document(rows)),
    "d",
    [{ ...snapshot, manifest }],
    "a",
  );
}

it("accepts exact W7 projection intersections, empty adjacency and null unknowns", async () => {
  const unknown = {
    ...row,
    id: "u",
    pair_id: null,
    start_tick: null,
    end_tick: null,
    ticks_per_second: null,
    status: "unknown",
    source_id: null,
    clock_kind: "logical",
  };
  const touch = {
    ...row,
    pair_id: "boundary",
    start_tick: "12",
    end_tick: "12",
    status: "adjacent",
  };
  const rows = [
    unknown,
    { ...touch, id: "x" },
    row,
    { ...touch, id: "y", track_id: "second" },
    { ...row, id: "right", track_id: "second" },
  ];
  const events = await scoped(rows);
  expect(
    events.map((event) => [
      event.witness.id,
      event.partner?.id,
      event.gapBefore,
    ]),
  ).toEqual([
    ["left", "right", false],
    ["right", "left", false],
    ["x", "y", true],
    ["y", "x", true],
    ["u", undefined, false],
  ]);
});

it("does not invent a second track for duplicate projections of one frozen measurement", async () => {
  const rows = await scoped([row, { ...row, id: "right" }]);
  expect(rows.map((event) => event.linked)).toEqual([false, false]);
  const touch = { ...row, start_tick: row.end_tick, status: "adjacent" };
  await expect(
    scoped([touch, { ...touch, id: "right", start_tick: "10" }]),
  ).rejects.toMatchObject({ code: "invalid" });
});

it("checks actual half-open endpoints beyond the safe-integer boundary across tick rates", async () => {
  const base = 2n ** 60n;
  const first = {
    ...row,
    start_tick: String(base),
    end_tick: String(base + 1n),
    status: "adjacent",
  };
  const second = {
    ...first,
    id: "right",
    start_tick: String(2n * base + 2n),
    end_tick: String(2n * base + 4n),
    ticks_per_second: "2",
  };
  expect((await scoped([first, second]))[0].linked).toBe(true);
  await expect(
    scoped([first, { ...second, start_tick: String(2n * base + 3n) }]),
  ).rejects.toMatchObject({ code: "invalid" });
  await expect(
    scoped([
      { ...first, status: "overlap" },
      { ...second, status: "overlap" },
    ]),
  ).rejects.toMatchObject({ code: "invalid" });
});

it("maps two frozen clips back to their authorized source using exact offsets and enforces recorded bounds", async () => {
  const probe = {
    duration_ms: 3000,
    codec: "",
    format: "",
    width: 0,
    height: 0,
    frame_rate: 0,
    rotation: 0,
    audio_tracks: 0,
    channels: 0,
    sample_rate: 0,
  };
  const clip = (id: string, start: number): FileItem => ({
    ...video,
    id,
    media: {
      probe,
      source_asset_id: "root",
      source_file_id: "root",
      source_start_ms: start,
      source_end_ms: start + 3000,
    },
  });
  const manifest = [clip("a", 2000), clip("b", 3500), { ...video, id: "root" }];
  const local = { ...row, start_tick: "1", end_tick: "2" };
  const other = {
    ...local,
    id: "right",
    asset_id: "b",
    source_id: "b",
    start_tick: "0",
    end_tick: "1",
  };
  expect((await scoped([local, other], manifest))[0].partner?.asset_id).toBe(
    "b",
  );
  expect(
    (await scoped([local, other], manifest.slice(0, 2))).every(
      (event) => !event.linked,
    ),
  ).toBe(true);
  const global = {
    ...local,
    source_id: "root",
    start_tick: "3500",
    end_tick: "4000",
    ticks_per_second: "1000",
  };
  expect(
    (
      await scoped(
        [global, { ...global, id: "right", asset_id: "b" }],
        manifest,
      )
    )[0].linked,
  ).toBe(true);
  await expect(
    scoped([{ ...local, end_tick: "5" }, other], manifest),
  ).rejects.toMatchObject({ code: "invalid" });
  await expect(
    scoped([{ ...global, start_tick: "1" }, other], manifest),
  ).rejects.toMatchObject({ code: "invalid" });
});

it("keeps unrelated clocks, unmeasured capture claims and nonmedia assets independent", async () => {
  const manifest = [video, { ...video, id: "b" }];
  const sensor = { ...row, source_id: "shared-name" };
  const partner = { ...sensor, id: "r", asset_id: "b" };
  for (const rows of [
    [sensor, partner],
    [row, { ...row, id: "r", asset_id: "b", source_id: "b" }],
    [
      { ...row, clock_kind: "capture" },
      { ...row, id: "r", clock_kind: "capture" },
    ],
  ]) {
    expect(
      (await scoped(rows, manifest)).every(
        (event) => !event.partner && !event.linked,
      ),
    ).toBe(true);
  }
  expect(
    (
      await scoped([row, { ...row, id: "r" }], [{ ...video, modality: "text" }])
    )[0].linked,
  ).toBe(false);
});

it("requires the selection and every asset in the same frozen version of this dataset", async () => {
  const report = await read(document());
  const different = {
    ...snapshot,
    id: "old",
    manifest: [{ ...video, id: "other", filename: video.filename }],
  };
  for (const check of [
    () => scopeWitnesses(report, "other", [snapshot], "a"),
    () => scopeWitnesses(report, "d", [different], "a"),
    () => scopeWitnesses(report, "d", [snapshot], "other"),
    () =>
      scopeWitnesses(
        { ...report, source_version: "old" },
        "d",
        [snapshot, different],
        "a",
      ),
    () =>
      scopeWitnesses(
        {
          ...report,
          witnesses: [
            report.witnesses[0],
            { ...report.witnesses[1], asset_id: "other" },
          ],
        },
        "d",
        [snapshot, different],
        "a",
      ),
  ])
    expect(check).toThrow(expect.objectContaining({ code: "mismatch" }));
});

it("rejects extra fields, unsafe identifiers, incomplete coordinates and malformed decimals", async () => {
  for (const fields of [
    { html: "ok" },
    { href: "remote" },
    { id: "<b>name</b>" },
    { source_id: "https://example.invalid/" },
    { track_id: "//example.invalid" },
    { source_id: "javascript:bad" },
    { id: "x\n" },
    { start_tick: 1 },
    { start_tick: "1e0" },
    { start_tick: "-0" },
    { start_tick: "01" },
    { end_tick: "9" },
    { end_tick: "10" },
    { ticks_per_second: "0" },
    { ticks_per_second: "-2" },
    { ticks_per_second: null },
    { start_tick: null },
    { start_tick: "1".repeat(82) },
    { ticks_per_second: "1".repeat(81) },
    { clock_kind: "utc" },
    { clock_kind: "logical" },
    { clock_kind: "unknown" },
    { status: "gap" },
    { status: "unknown" },
    { pair_id: null },
    { pair_id: "" },
    { asset_id: "" },
  ])
    await expect(
      read(
        document([
          { ...row, ...fields },
          { ...row, id: "right" },
        ]),
      ),
    ).rejects.toMatchObject({ code: "invalid" });
  for (const value of [
    null,
    [],
    {},
    { ...document(), dataset_id: "<x>" },
    { ...document(), complete: "false" },
    { ...document(), schema_version: "other" },
    { ...document(), extra: true },
  ]) {
    await expect(read(value)).rejects.toMatchObject({ code: "invalid" });
  }
});

it("rejects repeated IDs and inconsistent, orphaned or oversized pairs", async () => {
  const unavailable = {
    ...row,
    start_tick: null,
    end_tick: null,
    ticks_per_second: null,
    status: "unknown",
  };
  for (const rows of [
    [row, row],
    [row],
    [row, { ...row, id: "two", status: "adjacent" }],
    [row, { ...row, id: "two" }, { ...row, id: "three" }],
    [unavailable, { ...unavailable, id: "two" }],
  ]) {
    await expect(read(document(rows))).rejects.toMatchObject({
      code: "invalid",
    });
  }
});

it("checks bytes before reading and permits the exact maximum document and row counts", async () => {
  const payload = JSON.stringify(document());
  const exact = new File([payload.padEnd(MAX_WITNESS_BYTES)], "exact.json");
  expect((await readWitnessFile(exact)).witnesses).toHaveLength(2);
  const reader = vi.spyOn(FileReader.prototype, "readAsArrayBuffer");
  try {
    await expect(
      readWitnessFile(new File([exact, " "], "oversize.json")),
    ).rejects.toMatchObject({ code: "limit" });
    expect(reader).not.toHaveBeenCalled();
  } finally {
    reader.mockRestore();
  }
  const compact = {
    ...row,
    asset_id: "a",
    source_id: null,
    pair_id: null,
    track_id: "t",
    clock_kind: "unknown",
    status: "unknown",
    start_tick: null,
    end_tick: null,
    ticks_per_second: null,
  };
  const rows = Array.from({ length: 10_000 }, (_, id) => ({
    ...compact,
    id: String(id),
  }));
  expect((await read(document(rows))).witnesses).toHaveLength(10_000);
  await expect(
    read(document([...rows, { ...compact, id: "extra" }])),
  ).rejects.toMatchObject({ code: "limit" });
});

it("rejects malformed or non-UTF-8 input", async () => {
  for (const data of ["{", new Uint8Array([0xff])]) {
    await expect(
      readWitnessFile(new File([data], "bad.json")),
    ).rejects.toMatchObject({ code: "invalid" });
  }
});
