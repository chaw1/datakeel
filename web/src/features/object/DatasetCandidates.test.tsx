import { act, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { dataset, version } from "../../test/fixtures";

import { ObjectFacts } from "./ObjectFacts";
import { ObjectPage } from "./ObjectPage";
import { mockObjects, objectData, sample } from "./testFixtures";

function response(next: string | null, truncated = false) {
  return new Response(
    JSON.stringify({
      items: [
        {
          ...sample,
          assertions: [{ status: "candidate" }, { status: "accepted" }],
        },
      ],
      total: 2,
      next_cursor: next,
      truncated,
    }),
  );
}

function delayedPage() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

it("opens a dataset datasheet while candidate pages are pending and never reports partial counts", async () => {
  const base = mockObjects();
  const last = delayedPage();
  const queries: Array<{
    cursor: string | null;
    include_deleted: boolean;
    version_ids: string[];
  }> = [];
  vi.stubGlobal("fetch", (path: string, init?: RequestInit) => {
    if (path.endsWith("/datasheets"))
      return Promise.resolve(new Response("[]"));
    if (path !== "/api/evidence/query") return base(path, init);
    if (typeof init?.body !== "string")
      throw new Error("Expected a JSON request");
    queries.push(JSON.parse(init.body) as (typeof queries)[number]);
    return queries.length === 1
      ? Promise.resolve(response("next"))
      : last.promise;
  });
  render(
    <ObjectPage
      target={{
        kind: "dataset",
        id: dataset.id,
        versionId: version.id,
        tab: "datasheets",
      }}
    />,
  );
  expect(await screen.findByLabelText("Dataset version")).toBeVisible();
  await waitFor(() => {
    expect(queries).toHaveLength(2);
  });
  expect(queries.map((q) => q.cursor)).toEqual([null, "next"]);
  for (const query of queries) {
    expect(query.include_deleted).toBe(false);
    expect(query.version_ids).toEqual([version.id]);
  }
  expect(
    screen.getByRole("link", { name: "Candidate assertions …" }),
  ).toHaveAttribute("aria-busy", "true");
  await act(async () => {
    last.resolve(response(null));
    await last.promise;
  });
  expect(
    await screen.findByRole("link", { name: "Candidate assertions 2" }),
  ).not.toHaveAttribute("aria-busy");
  expect(screen.getByLabelText("Dataset version")).toBeVisible();
});

it("marks a truncated result as a lower bound and cancels stale counts on a new snapshot", async () => {
  const late = delayedPage();
  const fetch = vi
    .fn<(path: string, init?: RequestInit) => Promise<Response>>()
    .mockReturnValueOnce(late.promise)
    .mockResolvedValueOnce(response(null, true));
  vi.stubGlobal("fetch", fetch);
  const data = { ...objectData, deferredCandidates: true, samples: [] };
  const { rerender } = render(<ObjectFacts data={data} target={data.target} />);
  const next = { ...data, target: { ...data.target, id: "next" } };
  rerender(<ObjectFacts data={next} target={next.target} />);
  expect(fetch.mock.calls[0][1]?.signal?.aborted).toBe(true);
  expect(
    await screen.findByRole("link", { name: "Candidate assertions ≥1" }),
  ).toBeVisible();
  await act(async () => {
    late.resolve(response("stale-cursor"));
    await late.promise;
  });
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(
    screen.getByRole("link", { name: "Candidate assertions ≥1" }),
  ).toBeVisible();
});

it("keeps the evidence link when the count fails and retries on a fresh snapshot", async () => {
  const fetch = vi
    .fn()
    .mockRejectedValueOnce(new TypeError("Unavailable"))
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          items: [],
          total: 0,
          next_cursor: null,
          truncated: false,
        }),
      ),
    );
  vi.stubGlobal("fetch", fetch);
  const data = { ...objectData, deferredCandidates: true, samples: [] };
  const { rerender } = render(<ObjectFacts data={data} target={data.target} />);
  const link = await screen.findByRole("link", {
    name: "Candidate assertions —",
  });
  expect(link.getAttribute("href")).toContain("tab=evidence");
  expect(link.title).toContain("Count unavailable");
  rerender(<ObjectFacts data={{ ...data }} target={data.target} />);
  expect(
    await screen.findByRole("link", { name: "Candidate assertions 0" }),
  ).toBeVisible();
});
