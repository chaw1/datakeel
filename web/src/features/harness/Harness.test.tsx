import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";

import { trace } from "../../test/agentFixtures";

import { CallChain } from "./CallChain";
import { CallStatistics } from "./CallStatistics";

it("separates the unknown billing contribution and computes nearest-rank P50 and P95 for the supplied calls", () => {
  const timings = [900, 0, 86, 52];
  render(
    <CallStatistics
      traces={timings.map((latency_ms, index) => ({
        ...trace,
        id: String(index),
        latency_ms,
        billing_status: index ? "actual" : "unknown",
        cost_usd: index ? "0.00024" : "0.0115",
      }))}
    />,
  );
  const metrics = within(
    screen.getByRole("region", { name: "Model call metrics" }),
  );
  expect(metrics.getByText("$0.012220")).toBeVisible();
  expect(
    metrics.getByText("Includes $0.011500 in reserved estimates for 1 call"),
  ).toBeVisible();
  expect(metrics.getByText("P50").nextElementSibling).toHaveTextContent(
    "52 ms",
  );
  expect(metrics.getByText("P95").nextElementSibling).toHaveTextContent(
    "900 ms",
  );
  expect(metrics.getByText("4 measured calls · max 900 ms")).toBeVisible();
});

it("preserves measured zero latency and omits statistics without samples", () => {
  const view = render(
    <CallStatistics traces={[{ ...trace, latency_ms: 0 }]} />,
  );
  expect(screen.getByText("P95").nextElementSibling).toHaveTextContent("0 ms");
  expect(
    screen.getByText("Calculated from reported token usage"),
  ).toBeVisible();
  view.rerender(<CallStatistics traces={[]} />);
  expect(
    screen.queryByRole("region", { name: "Model call metrics" }),
  ).not.toBeInTheDocument();
});

it("keeps delegated calls with the accounting conversation and lets readers collapse one chain independently", async () => {
  const user = userEvent.setup();
  render(
    <CallChain
      traces={[
        trace,
        {
          ...trace,
          id: "other",
          conversation_id: "independent",
          model: "other-model",
        },
        {
          ...trace,
          id: "delegated",
          conversation_id: "child",
          accounting_conversation_id: trace.conversation_id,
          model: "child-model",
          depth: 1,
          agent_path: "main/research",
          call_type: "extraction",
          parent_tool_call_id: "tool-7",
        },
      ]}
    />,
  );
  const owned = screen.getByRole("group", {
    name: "Conversation conversation-1",
  });
  const group = within(owned);
  const toggle = group.getByText("Conversation conversation-1");
  expect(group.getByText("Model calls: 2")).toBeVisible();
  expect(group.getByText("child-model")).toBeVisible();
  expect(group.getByText("main/research")).toBeVisible();
  expect(group.getByText("tool-7")).toBeVisible();
  expect(group.getByText("Extraction")).toBeVisible();
  await user.click(toggle);
  expect(owned).not.toHaveAttribute("open");
  expect(screen.getByRole("heading", { name: "other-model" })).toBeVisible();
  await user.click(toggle);
  expect(group.getByRole("heading", { name: "child-model" })).toBeVisible();
});
it("keeps long call histories compact until their group is opened", async () => {
  const traces = Array.from({ length: 6 }, (_, i) => ({
    ...trace,
    id: String(i),
    model: "model-" + String(i),
  }));
  render(<CallChain traces={traces} />);
  const group = screen.getByRole("group", {
    name: "Conversation conversation-1",
  });
  expect(group).not.toHaveAttribute("open");
  await userEvent.click(screen.getByText("Conversation conversation-1"));
  expect(group).toHaveAttribute("open");
  expect(screen.getByText("model-5")).toBeVisible();
});
