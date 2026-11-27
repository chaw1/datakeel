import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import { actionPlan } from "../../test/actionFixtures";
import { agentEvent, conversation, planEvent } from "../../test/agentFixtures";

import { RejectedPlanBar } from "./RejectedPlanBar";

import type { Conversation } from "../../api/types";

function paused(status: "PREPARED" | "REJECTED"): Conversation {
  return {
    ...conversation,
    rejection_reasons: { [actionPlan.id]: "Preserve originals" },
    events: [
      {
        ...planEvent,
        outcome: {
          ...planEvent.outcome,
          name: "delete_files",
          status: "SUCCEEDED",
          requires_approval: true,
          plan: { ...actionPlan, status },
        },
      },
      agentEvent("stopped", { stop_reason: "approval_required" }),
      agentEvent("done"),
    ],
  };
}
afterEach(() => {
  vi.unstubAllGlobals();
});

it("shows the authoritative reason and sends optional guidance", async () => {
  const onReplan = vi.fn().mockResolvedValue(undefined);
  const user = userEvent.setup();
  render(
    <RejectedPlanBar
      conversation={paused("REJECTED")}
      busy={false}
      onReplan={onReplan}
    />,
  );
  expect(screen.getByText("Preserve originals")).toBeVisible();
  await user.type(
    screen.getByLabelText("Additional guidance (optional)"),
    "Preview first",
  );
  await user.click(
    screen.getByRole("button", { name: "Replan with rejection reason" }),
  );
  expect(onReplan).toHaveBeenCalledWith(actionPlan.id, "Preview first");
});

it("requires a reason and awaits persisted rejection before replanning", async () => {
  const order: string[] = [];
  const fetchMock = vi.fn((_url: string, options: RequestInit) => {
    order.push("rejected");
    expect(
      JSON.parse(typeof options.body === "string" ? options.body : "{}"),
    ).toMatchObject({
      approve: false,
      reason: "Keep source files",
      plan_digest: actionPlan.plan_digest,
    });
    return Promise.resolve(
      Response.json({ ...actionPlan, status: "REJECTED" }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  const onReplan = vi.fn(() => {
    order.push("replanned");
    return Promise.resolve();
  });
  const user = userEvent.setup();
  render(
    <RejectedPlanBar
      plan={{ ...actionPlan, status: "PREPARED" }}
      busy={false}
      onReplan={onReplan}
    />,
  );
  expect(
    screen.getByRole("button", { name: "Reject & Replan" }),
  ).toBeDisabled();
  await user.type(
    screen.getByLabelText("Rejection reason"),
    "Keep source files",
  );
  await user.click(screen.getByRole("button", { name: "Reject & Replan" }));
  await waitFor(() => {
    expect(onReplan).toHaveBeenCalledOnce();
  });
  expect(fetchMock).toHaveBeenCalledWith(
    `/api/approvals/${actionPlan.id}`,
    expect.anything(),
  );
  expect(order).toEqual(["rejected", "replanned"]);
});

it("does not replan if persisting the rejection fails", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ detail: "Conflict" }, { status: 409 }),
      ),
  );
  const onReplan = vi.fn();
  const user = userEvent.setup();
  render(
    <RejectedPlanBar
      plan={{ ...actionPlan, status: "PREPARED" }}
      busy={false}
      onReplan={onReplan}
    />,
  );
  await user.type(
    screen.getByLabelText("Rejection reason"),
    "Keep source files",
  );
  await user.click(screen.getByRole("button", { name: "Reject & Replan" }));
  expect(await screen.findByRole("alert")).toBeVisible();
  expect(onReplan).not.toHaveBeenCalled();
});

it("disables streaming actions and hides old rejection after subsequent activity", () => {
  const value = paused("REJECTED");
  const { rerender } = render(
    <RejectedPlanBar conversation={value} busy onReplan={vi.fn()} />,
  );
  expect(
    screen.getByRole("button", { name: "Replan with rejection reason" }),
  ).toBeDisabled();
  rerender(
    <RejectedPlanBar
      conversation={{
        ...value,
        events: [
          ...value.events,
          agentEvent("text", { text: "New response" }),
          agentEvent("done"),
        ],
      }}
      busy={false}
      onReplan={vi.fn()}
    />,
  );
  expect(
    screen.queryByRole("button", { name: "Replan with rejection reason" }),
  ).toBeNull();
});
