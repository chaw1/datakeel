import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { conversation, cost, trace } from "../test/agentFixtures";
import { ops } from "../test/harnessFixtures";

import { TracesPage } from "./TracesPage";

it("loads selected conversation traces and all three cost grouping dimensions", async () => {
  const user = userEvent.setup();
  const fetch = vi.fn((path: string) =>
    Promise.resolve(
      new Response(
        JSON.stringify(
          path.includes("/trace-tree/")
            ? { spans: [] }
            : path.includes("/ops")
              ? ops
              : path.includes("/evaluations")
                ? []
                : path.includes("/costs")
                  ? [{ ...cost, group_by: path.split("=")[1] }]
                  : path.includes("/traces")
                    ? [trace]
                    : [conversation],
        ),
      ),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  render(
    <TracesPage conversationId="conversation-1" onConversation={vi.fn()} />,
  );
  expect(
    await screen.findByRole("region", { name: "Input token segments" }),
  ).toBeVisible();
  expect(fetch).toHaveBeenCalledWith(
    "/api/harness/traces?conversation_id=conversation-1",
    expect.anything(),
  );
  expect(
    await screen.findByText(
      "No execution spans have been recorded for this conversation.",
    ),
  ).toBeVisible();
  expect(fetch).toHaveBeenCalledWith(
    "/api/harness/trace-tree/conversation-1",
    expect.anything(),
  );
  await user.click(screen.getByRole("button", { name: "Refresh" }));
  await waitFor(() => {
    expect(
      fetch.mock.calls.filter(([path]) => path.includes("/trace-tree/")),
    ).toHaveLength(2);
  });
  const group = screen.getByRole("combobox", { name: "Group costs by" });
  await user.selectOptions(group, "day");
  await waitFor(() => {
    expect(fetch).toHaveBeenCalledWith(
      "/api/harness/costs?group_by=day",
      expect.anything(),
    );
  });
  await user.selectOptions(group, "model");
  await waitFor(() => {
    expect(fetch).toHaveBeenCalledWith(
      "/api/harness/costs?group_by=model",
      expect.anything(),
    );
  });
  expect(fetch).toHaveBeenCalledWith(
    "/api/harness/costs?group_by=conversation",
    expect.anything(),
  );
});

it("shows separate empty trace and cost summaries after successful reads", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        new Response(JSON.stringify(path.includes("/ops") ? ops : [])),
      ),
    ),
  );
  render(<TracesPage conversationId="" onConversation={vi.fn()} />);
  expect(
    screen.getByText("Select a conversation to inspect its execution tree."),
  ).toBeVisible();
  expect(fetch).not.toHaveBeenCalledWith(
    expect.stringContaining("/trace-tree/"),
    expect.anything(),
  );
  expect(
    await screen.findByText("No usage has been recorded yet."),
  ).toBeVisible();
  expect(
    await screen.findByText(
      "No model calls have been recorded for this selection.",
    ),
  ).toBeVisible();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});
it.each([
  ["/traces", "No model calls have been recorded for this selection."],
  ["/costs", "No usage has been recorded yet."],
])(
  "retries a failed %s read without presenting it as empty",
  async (endpoint, emptyLabel) => {
    const user = userEvent.setup();
    let failed = false;
    const fetch = vi.fn((path: string) => {
      if (path.includes(endpoint) && !failed) {
        failed = true;
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Service unavailable" }), {
            status: 500,
          }),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify(path.includes("/ops") ? ops : [])),
      );
    });
    vi.stubGlobal("fetch", fetch);
    render(<TracesPage conversationId="" onConversation={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "500 Service unavailable",
    );
    expect(screen.queryByText(emptyLabel)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(emptyLabel)).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      fetch.mock.calls.filter(([path]) => path.includes(endpoint)),
    ).toHaveLength(2);
  },
);

it("switches the scoped model measurements while preserving workspace cost groups", async () => {
  const other = "outside-history";
  const fetch = vi.fn((path: string) => {
    if (path.startsWith("/api/harness/traces")) {
      const calls = path.includes(other)
        ? [
            {
              ...trace,
              conversation_id: other,
              model: "new-model",
              cost_usd: "0.09",
            },
          ]
        : [trace];
      return Promise.resolve(new Response(JSON.stringify(calls)));
    }
    const payload = path.includes("/trace-tree/")
      ? { spans: [] }
      : path.includes("/ops")
        ? ops
        : path.includes("/costs")
          ? [cost]
          : path.includes("/conversations")
            ? [conversation]
            : [];
    return Promise.resolve(new Response(JSON.stringify(payload)));
  });
  vi.stubGlobal("fetch", fetch);
  const onConversation = vi.fn();
  const view = render(
    <TracesPage
      conversationId={conversation.id}
      onConversation={onConversation}
    />,
  );
  const region = { name: "Model call metrics" };
  expect(
    within(await screen.findByRole("region", region)).getByText("$0.000240"),
  ).toBeVisible();
  view.rerender(
    <TracesPage conversationId={other} onConversation={onConversation} />,
  );
  expect(
    screen.getByRole("combobox", { name: "Filter conversation" }),
  ).toHaveDisplayValue(other);
  expect(
    within(await screen.findByRole("region", region)).getByText("$0.090000"),
  ).toBeVisible();
  expect(screen.getByRole("heading", { name: "new-model" })).toBeVisible();
  expect(
    screen.queryByRole("heading", { name: trace.model }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "View trace for conversation-1" }),
  ).toBeVisible();
  expect(
    fetch.mock.calls.filter(([path]) => path.includes("/costs")),
  ).toHaveLength(1);
  expect(fetch).toHaveBeenCalledWith(
    `/api/harness/trace-tree/${other}`,
    expect.anything(),
  );
});
