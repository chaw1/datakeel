import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { conversation } from "../test/agentFixtures";
import { dataset } from "../test/fixtures";

import { AgentPage } from "./AgentPage";

const props = {
  datasets: [dataset],
  datasetId: "",
  conversationId: "",
  onConversation: vi.fn(),
  onDataChanged: vi.fn(),
  onOpenReceipt: vi.fn(),
  onTrace: vi.fn(),
};

it("shows an object draft without a conversation and carries it into an explicit new one", async () => {
  window.location.hash = `#/agent?${new URLSearchParams({
    prompt: "Inspect this dataset",
    dataset: dataset.id,
  })}`;
  let created = false;
  const fetch = vi.fn((path: string, init?: RequestInit) => {
    if (init?.method === "POST") created = true;
    const value =
      path === "/api/agent/conversations" && init?.method !== "POST"
        ? created
          ? [conversation]
          : []
        : conversation;
    return Promise.resolve(new Response(JSON.stringify(value)));
  });
  vi.stubGlobal("fetch", fetch);
  render(<AgentPage {...props} />);
  await screen.findByText("Start a conversation to explore this workspace.");
  const input = screen.getByRole("textbox", { name: "Message" });
  expect(input).toHaveValue("Inspect this dataset");
  expect(input).toBeDisabled();
  expect(screen.getByLabelText("Dataset for a new conversation")).toHaveValue(
    dataset.id,
  );
  expect(
    fetch.mock.calls.every(
      ([, init]) => !init?.method || init.method === "GET",
    ),
  ).toBe(true);
  await userEvent.click(
    screen.getByRole("button", { name: "New conversation" }),
  );
  await waitFor(() => {
    expect(screen.getByRole("textbox", { name: "Message" })).toBeEnabled();
  });
  expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(
    "Inspect this dataset",
  );
  expect(
    fetch.mock.calls.filter(([, init]) => init?.method === "POST"),
  ).toHaveLength(1);
  expect(fetch.mock.calls.some(([path]) => path.endsWith("/messages"))).toBe(
    false,
  );
});

it("opens the conversation referenced by a signature sheet", async () => {
  window.location.hash = `#/agent?conversation=${conversation.id}`;
  const fetch = vi.fn((path: string) =>
    Promise.resolve(
      new Response(
        JSON.stringify(
          path === "/api/agent/conversations" ? [conversation] : conversation,
        ),
      ),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  render(<AgentPage {...props} conversationId="some-other-conversation" />);
  await waitFor(() => {
    expect(screen.getByRole("textbox", { name: "Message" })).toBeEnabled();
  });
  expect(
    fetch.mock.calls.some(([path]) => path.endsWith(`/${conversation.id}`)),
  ).toBe(true);
  expect(
    fetch.mock.calls.some(([path]) =>
      path.endsWith("/some-other-conversation"),
    ),
  ).toBe(false);
});

it("starts an empty workspace at the selected scope and mode without an inactive composer", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(Response.json([]))),
  );
  render(<AgentPage {...props} datasetId={dataset.id} />);
  expect(
    await screen.findByRole("heading", {
      name: "Start a conversation to explore this workspace.",
    }),
  ).toBeVisible();
  expect(
    screen.queryByRole("textbox", { name: "Message" }),
  ).not.toBeInTheDocument();
  expect(screen.getByText(dataset.name, { selector: "strong" })).toBeVisible();
  expect(screen.getByText("Controlled actions")).toBeVisible();
  await user.selectOptions(
    screen.getByLabelText("Dataset for a new conversation"),
    "",
  );
  await user.click(screen.getByRole("checkbox", { name: "Dry run" }));
  expect(
    screen.getByText("Workspace-wide", { selector: "strong" }),
  ).toBeVisible();
  expect(screen.queryByText("Controlled actions")).toBeNull();
  expect(
    screen.getByRole("button", { name: "New conversation" }),
  ).toBeEnabled();
});

it("resets conversation details and drafts together when switching sessions without key collisions", async () => {
  const second = {
    ...conversation,
    id: "second",
    config: { ...conversation.config, model: "second-model" },
  };
  const list = [conversation, second];
  vi.stubGlobal("fetch", (path: string) =>
    Promise.resolve(
      Response.json(
        path === "/api/agent/conversations"
          ? list
          : list.find((item) => path.endsWith(`/${item.id}`)),
      ),
    ),
  );
  const error = vi.spyOn(console, "error");
  try {
    const user = userEvent.setup();
    const view = render(
      <AgentPage {...props} conversationId={conversation.id} />,
    );
    await screen.findByText(conversation.config.model);
    const budget = () =>
      screen.getByText("Conversation budget", {
        selector: ".conversation-budget > summary",
      });
    await user.click(budget());
    expect(budget().closest("details")).toHaveAttribute("open");
    await user.type(screen.getByRole("textbox", { name: "Message" }), "draft");
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue(
      "draft",
    );
    view.rerender(<AgentPage {...props} conversationId={second.id} />);
    await screen.findByText(second.config.model);
    expect(screen.getByRole("textbox", { name: "Message" })).toHaveValue("");
    expect(budget().closest("details")).not.toHaveAttribute("open");
    expect(error).not.toHaveBeenCalled();
  } finally {
    error.mockRestore();
  }
});
