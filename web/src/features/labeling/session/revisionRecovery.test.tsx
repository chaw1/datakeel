import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { labelingProject, labelingTask } from "../../../test/labelingFixtures";
import { useTaskSessionData } from "../useTaskSessionData";

import { draftKey } from "./draftStorage";

import type { TaskWorkbench } from "../../../api/production";

const key = draftKey("local:project:task-1");
const request = vi.fn<typeof fetch>();
const annotation = {
  sample_id: "sample-1",
  annotator_id: "local",
  boxes: [{ category: "cat", x1: 10, y1: 10, x2: 30, y2: 40 }],
};
const plan = {
  id: "original-plan",
  actor: "local",
  plan_digest: "digest",
  operation_id: "original-operation",
  reversible: true,
  external: false,
  status: "PREPARED",
};
function taskAt(
  id: string,
  actor = "local",
  previous: string | null = null,
): TaskWorkbench {
  return {
    ...labelingTask,
    task: {
      ...labelingTask.task,
      state: "in_progress",
      latest_revision_id: id,
    },
    revisions: [
      {
        id,
        task_id: "task-1",
        actor,
        source: "human",
        previous_revision_id: previous,
        created_at: "2026-10-30T00:00:00Z",
        object_confidences: [],
        annotation: { ...annotation, annotator_id: actor },
      },
    ],
  };
}

const committed = taskAt("original-revision");
const receipt = {
  status: "SUCCEEDED",
  receipt: { quality: { details: committed.revisions[0] } },
};

function mount(task: TaskWorkbench) {
  const props = {
    task,
    project: labelingProject,
    actor: "local",
    canSync: true,
    onChanged: vi.fn(),
    onSnapshot: vi.fn(),
    registerGuard: vi.fn(),
  };
  return renderHook(() => useTaskSessionData(props).session);
}

function body(index: number) {
  const payload = request.mock.calls[index][1]?.body;
  if (typeof payload !== "string") throw new Error("Missing request body");
  return JSON.parse(payload) as Record<string, unknown>;
}

async function interrupt() {
  let disconnect!: (reason: Error) => void;
  request.mockResolvedValueOnce(Response.json(plan)).mockImplementationOnce(
    () =>
      new Promise<Response>((_resolve, reject) => {
        disconnect = reject;
      }),
  );
  const first = mount(labelingTask);
  act(() => {
    window.dispatchEvent(new Event("offline"));
    first.result.current.edit(annotation);
  });
  expect(first.result.current.status).toBe("offline");
  await act(async () => {
    window.dispatchEvent(new Event("online"));
    await vi.advanceTimersByTimeAsync(0);
  });
  expect(first.result.current.status).toBe("saving");
  expect(request).toHaveBeenCalledTimes(2);
  const id = body(0).request_id;
  expect(id).toBeTypeOf("string");
  expect(localStorage.getItem(key)).toContain(id);
  first.unmount();
  return () => {
    disconnect(new TypeError("Document unloaded"));
  };
}

async function tick() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(500);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  request.mockReset();
  vi.stubGlobal("fetch", request);
});
afterEach(() => {
  vi.useRealTimers();
});

it.each([
  ["before", labelingTask],
  ["after", committed],
] as const)(
  "reuses the same operation when reload reads the task %s the old save commits",
  async (_, task) => {
    const disconnect = await interrupt();
    request
      .mockResolvedValueOnce(Response.json({ ...plan, status: "EXECUTED" }))
      .mockResolvedValueOnce(Response.json(receipt))
      .mockResolvedValueOnce(Response.json(committed));
    const next = mount(task);
    expect(next.result.current.annotation).toEqual(annotation);
    await tick();
    expect(request.mock.calls.map(([url]) => url)).toEqual([
      "/api/actions/save_revision/prepare",
      "/api/actions/original-plan/execute",
      "/api/actions/save_revision/prepare",
      "/api/actions/original-plan/execute",
      "/api/production/tasks/task-1/workbench",
    ]);
    expect(body(2)).toEqual(body(0));
    expect(body(2)).toMatchObject({ previous_revision_id: null, annotation });
    expect(body(3)).toEqual(body(1));
    expect(body(3).operation_id).toBe("original-operation");
    expect(next.result.current).toMatchObject({
      status: "saved",
      dirty: false,
      revisionId: "original-revision",
    });
    disconnect();
    await tick();
    expect(localStorage.getItem(key)).toBeNull();
  },
);

it.each([
  ["another actor", taskAt("foreign", "different-actor")],
  ["another generation", taskAt("newer", "local", "foreign")],
] as const)("does not retry over %s after a lost response", async (_, task) => {
  const disconnect = await interrupt();
  const next = mount(task);
  disconnect();
  await tick();
  expect(next.result.current).toMatchObject({
    status: "conflict",
    dirty: true,
    annotation,
  });
  expect(request).toHaveBeenCalledTimes(2);
  expect(localStorage.getItem(key)).not.toBeNull();
});

it("does not execute an uncommitted plan over a same-actor edit with identical content", async () => {
  const disconnect = await interrupt();
  request.mockResolvedValueOnce(Response.json(plan));
  const next = mount(taskAt("other-tab"));
  disconnect();
  await tick();
  expect(body(2)).toEqual(body(0));
  expect(request).toHaveBeenCalledTimes(3);
  expect(next.result.current).toMatchObject({
    status: "conflict",
    dirty: true,
    annotation,
  });
  next.unmount();
  const reopened = mount(taskAt("other-tab"));
  await tick();
  expect(reopened.result.current.status).toBe("conflict");
  expect(request).toHaveBeenCalledTimes(3);
});

it("keeps the local draft when the replayed receipt has since been superseded", async () => {
  const disconnect = await interrupt();
  request
    .mockResolvedValueOnce(Response.json({ ...plan, status: "EXECUTED" }))
    .mockResolvedValueOnce(Response.json(receipt))
    .mockResolvedValueOnce(
      Response.json(taskAt("newer", "different-actor", "original-revision")),
    );
  const next = mount(labelingTask);
  disconnect();
  await tick();
  expect(next.result.current).toMatchObject({
    status: "conflict",
    dirty: true,
    annotation,
  });
  expect(localStorage.getItem(key)).not.toBeNull();
  expect(request).toHaveBeenCalledTimes(5);
});
