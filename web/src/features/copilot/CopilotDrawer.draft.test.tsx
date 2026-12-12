import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { createConversation, streamMessage } from "../../api/agent";
import { conversation } from "../../test/agentFixtures";

import { CopilotDrawer } from "./CopilotDrawer";

vi.mock("../../api/agent", () => ({
  createConversation: vi.fn(),
  streamMessage: vi.fn(),
  exportConversationUrl: () => "/export",
}));
vi.mock("../../api/client", () => ({
  get: () => Promise.resolve(conversation),
}));

const initial = "  Inspect\n  the original version.  ";
function input() {
  return screen.getByRole("textbox", { name: "Message" });
}
function drawer(version = "v1", draftPrompt = "", open = true) {
  return (
    <CopilotDrawer
      open={open}
      route={{ page: "kg", params: new URLSearchParams() }}
      summary={{
        datasetId: "dataset-1",
        context: {
          dataset_id: "dataset-1",
          version_id: version,
          selected_ids: [],
        },
        chips: [{ key: "version", value: version }],
      }}
      draftPrompt={draftPrompt}
      onClearDraft={vi.fn()}
      onToggle={vi.fn()}
      onClose={vi.fn()}
      onOpenReceipt={vi.fn()}
      onDataChanged={vi.fn()}
    />
  );
}
function holdCreation() {
  let resolve!: () => void;
  vi.mocked(createConversation).mockReturnValueOnce(
    new Promise((done) => {
      resolve = () => {
        done({ conversation, setup: { provider: "fake", model: "fake-demo" } });
      };
    }),
  );
  return () =>
    act(async () => {
      resolve();
      await Promise.resolve();
    });
}
async function send() {
  await userEvent.click(screen.getByRole("button", { name: "Send message" }));
}
async function start() {
  const finish = holdCreation();
  const view = render(drawer());
  fireEvent.change(input(), { target: { value: initial } });
  await send();
  expect(input()).toBeDisabled();
  return { finish, view };
}

it.each(["pause", "close", "stop"])(
  "recovers an unsent first message on %s without sending it later",
  async (action) => {
    const { finish, view } = await start();
    if (action === "close") {
      view.rerender(drawer("v1", "", false));
      view.rerender(drawer());
    } else {
      await userEvent.click(
        screen.getByRole("button", {
          name: action === "pause" ? "Attach current view" : "Stop",
        }),
      );
    }
    expect(input()).toHaveValue(initial);
    expect(input()).toBeEnabled();
    expect(screen.getByText(/Draft restored/)).toBeVisible();
    await finish();
    expect(streamMessage).not.toHaveBeenCalled();
    expect(input()).toHaveValue(initial);
  },
);

it("keeps a newer search draft and lets the user recover the previous one", async () => {
  const { finish, view } = await start();
  view.rerender(drawer("v2", "New search result"));
  expect(input()).toHaveValue("New search result");
  await userEvent.type(input(), " edited");
  await finish();
  expect(input()).toHaveValue("New search result edited");
  const swap = () => screen.getByRole("button", { name: /Switch drafts/ });
  await userEvent.click(swap());
  expect(input()).toHaveValue(initial);
  await userEvent.click(swap());
  expect(input()).toHaveValue("New search result edited");
  expect(streamMessage).not.toHaveBeenCalled();
});

it("ignores a late creation while the restored draft is being sent in the new scope", async () => {
  const { finish, view } = await start();
  view.rerender(drawer("v2"));
  expect(input()).toHaveValue(initial);
  const second = holdCreation();
  await send();
  await finish();
  expect(input()).toBeDisabled();
  expect(streamMessage).not.toHaveBeenCalled();
  const errors = vi.spyOn(console, "error");
  try {
    await second();
    await waitFor(() => {
      expect(input()).toBeEnabled();
    });
    expect(streamMessage).toHaveBeenCalledExactlyOnceWith(
      conversation.id,
      expect.objectContaining({
        content: initial.trim(),
        context: {
          dataset_id: "dataset-1",
          version_id: "v2",
          selected_ids: [],
        },
      }),
      expect.any(Function),
      expect.any(AbortSignal),
    );
    expect(input()).toHaveValue("");
    expect(errors).not.toHaveBeenCalled();
  } finally {
    errors.mockRestore();
  }
});

it("restores a failed creation without replacing a new search prompt", async () => {
  vi.mocked(createConversation).mockRejectedValueOnce(new Error("Offline"));
  const view = render(drawer());
  fireEvent.change(input(), { target: { value: initial } });
  await send();
  expect(await screen.findByRole("alert")).toHaveTextContent("Offline");
  expect(input()).toHaveValue(initial);
  view.rerender(drawer("v1", "New prompt"));
  expect(input()).toHaveValue("New prompt");
  await userEvent.click(screen.getByRole("button", { name: /Switch drafts/ }));
  expect(input()).toHaveValue(initial);
  expect(streamMessage).not.toHaveBeenCalled();
});
