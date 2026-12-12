import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { translator } from "../../../i18n/context";
import { draft, human, task } from "../../../test/taskAiFixtures";

import {
  available,
  changes,
  checked,
  current,
  edge,
  original,
  path,
  report,
  source,
} from "./candidateFixtures";
import {
  button,
  drawer,
  edit,
  mockApi,
  open,
  respond,
} from "./candidateTestHarness";

const t = translator("en");

function pending() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

it("loads only an expanded revision and labels each changed box with its source and reason", async () => {
  const api = mockApi()
    .mockResolvedValueOnce(respond(source))
    .mockResolvedValueOnce(respond(report));
  render(drawer());
  fireEvent.click(button(t("wbHistory")));
  expect(api).not.toHaveBeenCalled();
  fireEvent.click(button(t("wbPoolTitle")));
  expect(
    await screen.findByText("4 candidates · 2 kept · 2 suppressed"),
  ).toBeVisible();
  expect(api).toHaveBeenCalledWith(
    path,
    expect.objectContaining({ method: "GET" }),
  );
  expect(screen.getByLabelText(t("wbPoolConfidence"))).toHaveValue(0.5);
  expect(screen.getByLabelText(t("wbPoolArea"))).toHaveValue(8);
  expect(screen.getByRole("checkbox")).toBeChecked();
  edit(t("wbPoolConfidence"), "0.8");
  edit(t("wbPoolArea"), "12");
  edit(t("wbPoolOverlap"), "0.65");
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(button(t("wbPoolReplay")));
  expect(await screen.findByText(t("wbPoolPreview"))).toBeVisible();
  expect(api).toHaveBeenLastCalledWith(
    path + "/replay",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify(changes),
    }),
  );
  expect(api).toHaveBeenCalledTimes(2);
  const status = screen.getByRole("status");
  expect(status).toHaveTextContent("Kept boxes 2 → 2");
  expect(status).toHaveTextContent("1 restored · 1 removed");
  expect(status).toHaveTextContent(t("wbPoolCaution"));
  const restored = screen.getByText("Restored · 1").parentElement;
  const removed = screen.getByText("Removed · 1").parentElement;
  expect(restored).toHaveTextContent("cand-00003 · tile-0-0");
  expect(restored).toHaveTextContent("[480, 200, 511, 240]");
  expect(restored).toHaveTextContent("Cat · 92%");
  expect(restored).toHaveTextContent(t("wbPoolSeam"));
  expect(removed).toHaveTextContent(t("wbPoolLowScore"));
  expect(removed).toHaveTextContent("cand-00002");
  fireEvent.click(screen.getByText(t("wbPoolBaseline")));
  expect(screen.getByText("Kept cand-00002 instead")).toBeVisible();
  expect(screen.getByText("cand-00001 · Full image")).toBeVisible();
  edit(t("wbPoolArea"), "20");
  expect(screen.queryByText("Restored · 1")).toBeNull();
  fireEvent.click(button(t("wbPoolOriginal")));
  expect(screen.getByRole("checkbox")).toBeChecked();
  expect(screen.getByLabelText(t("wbPoolArea"))).toHaveValue(8);
  expect(button(t("wbPoolVerify"))).toBeEnabled();
});

it("prevents empty and invalid numeric overrides, verifies the baseline and sends only changed fields", async () => {
  const api = mockApi()
    .mockResolvedValueOnce(respond(source))
    .mockResolvedValueOnce(respond(checked))
    .mockResolvedValueOnce(
      respond({ ...checked, policy: { ...original, min_confidence: 0.6 } }),
    );
  open();
  await screen.findByLabelText(t("wbPoolConfidence"));
  for (const [label, value] of [
    [t("wbPoolConfidence"), ""],
    [t("wbPoolConfidence"), "1.01"],
    [t("wbPoolArea"), "-1"],
    [t("wbPoolOverlap"), "0"],
  ]) {
    edit(label, value);
    expect(button(t("wbPoolReplay"))).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent(t("wbPoolInvalid"));
    fireEvent.click(button(t("wbPoolOriginal")));
  }
  expect(api).toHaveBeenCalledTimes(1);
  fireEvent.click(button(t("wbPoolVerify")));
  expect(await screen.findByText(t("wbPoolOriginalVerified"))).toBeVisible();
  expect(screen.queryByText(t("wbPoolCaution"))).toBeNull();
  expect(api.mock.calls[1][1]?.body).toBe("{}");
  edit(t("wbPoolConfidence"), "0.6");
  fireEvent.click(button(t("wbPoolReplay")));
  expect(await screen.findByText(t("wbPoolPreview"))).toBeVisible();
  expect(api.mock.calls[2][1]?.body).toBe(
    JSON.stringify({ min_confidence: 0.6 }),
  );
});

it("offers no replay for legacy or human revisions and explains missing evidence in Chinese", () => {
  const api = mockApi();
  const zh = translator("zh");
  render(
    drawer(
      task([
        draft,
        { ...available, id: "over", candidate_pool_status: "over_limit" },
        { ...human, candidate_pool_status: "available" },
      ]),
      "zh",
    ),
  );
  fireEvent.click(button(zh("wbHistory")));
  expect(screen.getByText(zh("wbPoolOverLimit"))).toBeVisible();
  expect(screen.queryByText(zh("wbPoolTitle"))).toBeNull();
  expect(api).not.toHaveBeenCalled();
});

it("exports the full original revision and does not apply preview policy edits", async () => {
  const zh = translator("zh");
  const api = mockApi().mockResolvedValueOnce(respond(source));
  const create = vi.fn<(blob: Blob) => string>(() => "blob:fixture");
  const revoke = vi.fn();
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = create;
      static revokeObjectURL = revoke;
    },
  );
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => undefined);
  try {
    render(drawer(current, "zh"));
    fireEvent.click(button(zh("wbHistory")));
    fireEvent.click(button(zh("wbPoolTitle")));
    expect(await screen.findByText("候选 4 · 保留 2 · 淘汰 2")).toBeVisible();
    edit(zh("wbPoolConfidence"), "0.9");
    fireEvent.click(button(zh("wbPoolExport")));
    expect(click.mock.contexts[0]).toMatchObject({
      download: "candidates-draft.json",
    });
    const reader = new FileReader();
    const read = new Promise<string>((resolve) => {
      reader.onload = () => {
        resolve(typeof reader.result === "string" ? reader.result : "");
      };
    });
    reader.readAsText(create.mock.calls[0][0]);
    expect(JSON.parse(await read)).toEqual(source);
    await waitFor(() => {
      expect(revoke).toHaveBeenCalledWith("blob:fixture");
    });
    expect(api).toHaveBeenCalledOnce();
  } finally {
    click.mockRestore();
  }
});

it("keeps source and replay failures local, retries and rejects mismatched evidence", async () => {
  const api = mockApi()
    .mockResolvedValueOnce(new Response("denied", { status: 403 }))
    .mockResolvedValueOnce(respond({ ...source, sample_id: "other" }))
    .mockResolvedValueOnce(respond(source))
    .mockResolvedValueOnce(
      respond({ ...checked, source_digest: "b".repeat(64) }),
    )
    .mockRejectedValueOnce(new Error("service offline"))
    .mockResolvedValueOnce(respond(checked));
  open();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    t("wbPoolLoadError"),
  );
  fireEvent.click(button(t("retry")));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    t("wbPoolLoadError"),
  );
  expect(screen.queryByText(t("wbPoolExport"))).toBeNull();
  fireEvent.click(button(t("retry")));
  await screen.findByLabelText(t("wbPoolConfidence"));
  for (let attempt = 0; attempt < 2; attempt++) {
    fireEvent.click(button(t("wbPoolVerify")));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      t("wbPoolReplayError"),
    );
    expect(screen.queryByText(t("wbPoolOriginalVerified"))).toBeNull();
  }
  fireEvent.click(button(t("wbPoolVerify")));
  expect(await screen.findByText(t("wbPoolOriginalVerified"))).toBeVisible();
  expect(api).toHaveBeenCalledTimes(6);
});

it("ignores a late fetch after collapse and a late replay after switching tasks", async () => {
  const old = pending();
  const replay = pending();
  const secondId = "task/2 ?";
  const second = { ...current, task: { ...current.task, id: secondId } };
  const api = mockApi()
    .mockReturnValueOnce(old.promise)
    .mockResolvedValueOnce(respond(source))
    .mockReturnValueOnce(replay.promise)
    .mockResolvedValueOnce(
      respond({ ...source, task_id: secondId, model_name: "second" }),
    );
  const { rerender } = open();
  fireEvent.click(button(t("wbPoolTitle")));
  fireEvent.click(button(t("wbPoolTitle")));
  expect(await screen.findByText("local-vision · 1.0")).toBeVisible();
  await act(async () => {
    old.resolve(respond({ ...source, model_name: "stale" }));
    await old.promise;
  });
  expect(screen.queryByText("stale · 1.0")).toBeNull();
  fireEvent.click(button(t("wbPoolVerify")));
  expect(screen.getByLabelText(t("wbPoolConfidence"))).toBeDisabled();
  rerender(drawer(second));
  expect(button(t("wbPoolTitle"))).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(button(t("wbPoolTitle")));
  expect(await screen.findByText("second · 1.0")).toBeVisible();
  expect(api.mock.calls[3][0]).toBe(
    "/api/production/tasks/task%2F2%20%3F/revisions/draft/candidates",
  );
  await act(async () => {
    replay.resolve(respond(checked));
    await replay.promise;
  });
  expect(screen.queryByText(t("wbPoolOriginalVerified"))).toBeNull();
  expect(screen.queryByText("local-vision · 1.0")).toBeNull();
});

it("shows only a bounded initial decision list and the recorded absence of an edge filter", async () => {
  const pool = {
    ...source.pool,
    config: { ...source.pool.config, exclude_internal_edge_margin: 0 },
    policy: { ...source.pool.policy, exclude_internal_edge: false },
    candidates: Array.from({ length: 6 }, (_, i) => ({
      ...edge,
      candidate_id: String(i),
    })),
    kept_ids: ["0", "1", "2", "3", "4", "5"],
    counts: {
      ...source.pool.counts,
      raw_total: 6,
      kept: 6,
      internal_edge_truncated: 0,
      nms_duplicate: 0,
    },
    suppressed: [],
  };
  mockApi().mockResolvedValueOnce(respond({ ...source, pool }));
  open();
  expect(await screen.findByText(t("wbPoolNoEdges"))).toBeVisible();
  expect(screen.queryByRole("checkbox")).toBeNull();
  fireEvent.click(screen.getByText(t("wbPoolBaseline")));
  const entries = within(
    screen.getByRole("list", { name: t("wbPoolBaseline") }),
  );
  expect(entries.getAllByRole("listitem")).toHaveLength(5);
  fireEvent.click(button("Show 1 more"));
  expect(entries.getAllByRole("listitem")).toHaveLength(6);
});
