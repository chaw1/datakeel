import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { I18nContext, translator } from "../../i18n/context";
import { agentEvent, conversation } from "../../test/agentFixtures";
import { memory } from "../../test/memoryFixtures";

import { ConversationTranscript } from "./ConversationTranscript";
import { SaveAsMemoryModal } from "./SaveAsMemoryModal";

import type { MemoryCreate } from "../../api/types";

const request = vi.fn<typeof fetch>();
const response = (content = memory.content, datasetId: string | null = null) =>
  new Response(JSON.stringify({ ...memory, content, dataset_id: datasetId }));
const props = { content: "Quality threshold", onClose: vi.fn() };
function sent(index = 0) {
  const body = request.mock.calls[index]?.[1]?.body;
  if (typeof body !== "string") throw new Error("Expected a JSON request");
  return JSON.parse(body) as MemoryCreate;
}
function form() {
  const element = screen.getByRole("textbox").closest("form");
  if (!element) throw new Error("Expected a memory form");
  return element;
}

beforeEach(() => {
  request.mockReset().mockResolvedValue(response());
  props.onClose.mockReset();
  vi.stubGlobal("fetch", request);
});

it.each(["dataset-1", null])(
  "posts conversation provenance and its own scope %s through the complete capture loop",
  async (datasetId) => {
    request.mockResolvedValue(response("A useful finding", datasetId));
    render(
      <ConversationTranscript
        conversation={{
          ...conversation,
          config: { ...conversation.config, dataset_id: datasetId },
          events: [
            agentEvent("text", { text: "A useful finding" }),
            agentEvent("done"),
          ],
        }}
        context={{ dataset_id: "other-dataset", selected_ids: [] }}
        live={{ content: "", events: [] }}
        busy={false}
        onResolved={vi.fn()}
        onOpenReceipt={vi.fn()}
      />,
    );
    const trigger = screen.getByRole("button", { name: "Save as memory" });
    await userEvent.click(trigger);
    await userEvent.click(screen.getByRole("button", { name: "Save memory" }));
    await screen.findByRole("status");
    expect(sent()).toMatchObject({
      content: "A useful finding",
      dataset_id: datasetId,
      source_conversation_id: conversation.id,
    });
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  },
);

it("edits an answer, saves its dataset and provenance, and confirms returned redacted content", async () => {
  request.mockResolvedValue(response("Contact [REDACTED]", "dataset-1"));
  render(
    <SaveAsMemoryModal
      {...props}
      datasetId="dataset-1"
      conversationId="conversation-1"
    />,
  );
  const editor = screen.getByRole("textbox", { name: "Memory content" });
  expect(editor).toHaveFocus();
  expect(request).not.toHaveBeenCalled();
  expect(screen.getByRole("combobox")).toHaveValue("dataset-1");
  await userEvent.clear(editor);
  await userEvent.type(editor, " Contact user@example.org ");
  await userEvent.click(screen.getByRole("button", { name: "Save memory" }));
  expect(request).toHaveBeenCalledWith(
    "/api/agent/memories",
    expect.objectContaining({ method: "POST" }),
  );
  expect(sent()).toMatchObject({
    content: "Contact user@example.org",
    dataset_id: "dataset-1",
    source_conversation_id: "conversation-1",
  });
  expect(sent().idempotency_key).toMatch(/^[a-f0-9-]{36}$/);
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Saved for dataset dataset-1.",
  );
  expect(screen.getByText("Contact [REDACTED]")).toBeVisible();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Done" }));
  expect(props.onClose).toHaveBeenCalledOnce();
});

it("lets a dataset answer become a global memory only after explicit confirmation", async () => {
  render(<SaveAsMemoryModal {...props} datasetId="dataset-1" />);
  await userEvent.selectOptions(screen.getByRole("combobox"), "");
  expect(request).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Save memory" }));
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Saved as a global memory.",
  );
  expect(sent().dataset_id).toBeNull();
});

it("offers only global scope without a dataset and cancellation never sends a write", async () => {
  render(<SaveAsMemoryModal {...props} />);
  expect(screen.getAllByRole("option")).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(props.onClose).toHaveBeenCalledOnce();
  expect(request).not.toHaveBeenCalled();
});

it.each(["   ", "x".repeat(6001)])(
  "blocks blank or overlong content until it is edited",
  (content) => {
    render(<SaveAsMemoryModal {...props} content={content} />);
    expect(screen.getByRole("button", { name: "Save memory" })).toBeDisabled();
    fireEvent.submit(form());
    expect(request).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "Valid explicit memory" },
    });
    expect(screen.getByRole("button", { name: "Save memory" })).toBeEnabled();
  },
);

it("prevents duplicate submits and closing while a write is pending", async () => {
  let resolve: ((value: Response) => void) | undefined;
  request.mockReturnValue(
    new Promise<Response>((done) => {
      resolve = done;
    }),
  );
  render(<SaveAsMemoryModal {...props} />);
  fireEvent.submit(form());
  fireEvent.submit(form());
  expect(request).toHaveBeenCalledOnce();
  expect(screen.getByRole("textbox")).toBeDisabled();
  expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  await userEvent.keyboard("{Escape}");
  expect(props.onClose).not.toHaveBeenCalled();
  resolve?.(response());
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Saved as a global memory.",
  );
});

it("keeps edits and reuses a retry key after an ambiguous failure, then changes it for edited content", async () => {
  request.mockRejectedValue(new Error("Sensitive provider detail"));
  render(<SaveAsMemoryModal {...props} />);
  await userEvent.click(screen.getByRole("button", { name: "Save memory" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Your edits are kept",
  );
  expect(
    screen.queryByText("Sensitive provider detail"),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("textbox")).toHaveValue(props.content);
  await userEvent.click(screen.getByRole("button", { name: "Save memory" }));
  await waitFor(() => {
    expect(request).toHaveBeenCalledTimes(2);
  });
  expect(sent(1).idempotency_key).toBe(sent().idempotency_key);
  await userEvent.type(screen.getByRole("textbox"), " edited");
  request.mockResolvedValue(response());
  await userEvent.click(screen.getByRole("button", { name: "Save memory" }));
  await screen.findByRole("status");
  expect(sent(2).idempotency_key).not.toBe(sent().idempotency_key);
});

it("traps keyboard focus, supports Escape and restores the triggering control", async () => {
  const trigger = document.createElement("button");
  document.body.append(trigger);
  trigger.focus();
  const { unmount } = render(<SaveAsMemoryModal {...props} />);
  await userEvent.tab({ shift: true });
  expect(screen.getByRole("button", { name: "Save memory" })).toHaveFocus();
  await userEvent.tab();
  expect(screen.getByRole("textbox")).toHaveFocus();
  await userEvent.keyboard("{Escape}");
  expect(props.onClose).toHaveBeenCalledOnce();
  unmount();
  expect(trigger).toHaveFocus();
  trigger.remove();
});

it.each(["en", "zh"] as const)(
  "renders the complete capture flow in %s",
  async (locale) => {
    render(
      <I18nContext.Provider
        value={{ locale, setLocale: vi.fn(), t: translator(locale) }}
      >
        <SaveAsMemoryModal {...props} />
      </I18nContext.Provider>,
    );
    expect(screen.getByRole("dialog")).toHaveAccessibleName(
      locale === "en" ? "Save as memory" : "存为记忆",
    );
    await userEvent.click(
      screen.getByRole("button", {
        name: locale === "en" ? "Save memory" : "保存记忆",
      }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      locale === "en" ? "Saved as a global memory." : "已存为全局记忆。",
    );
  },
);
