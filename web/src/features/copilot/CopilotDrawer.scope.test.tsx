import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import {
  agentEvent,
  conversation,
  eventStream,
} from "../../test/agentFixtures";
import { dataset } from "../../test/fixtures";

import { CopilotDrawer } from "./CopilotDrawer";
import { CopilotTrigger } from "./CopilotTrigger";
import { derivePageContext } from "./pageContext";

import type { Dataset } from "../../api/types";
import type { Route } from "../../app/routing";

const datasetFixture: Dataset = {
  ...dataset,
  id: "ds-1",
  name: "Sensor Logs",
};

it("isolates the mobile dialog, cycles its controls, and gives focus back on close", async () => {
  const user = userEvent.setup();
  vi.stubGlobal("matchMedia", () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  const route: Route = { page: "kg", params: new URLSearchParams() };
  const dismiss = vi.fn();
  function renderView(open: boolean) {
    return (
      <>
        <main>
          <CopilotTrigger open={open} onToggle={vi.fn()} />
        </main>
        <CopilotDrawer
          open={open}
          route={route}
          summary={derivePageContext(route, datasetFixture, undefined, {
            page: "kg",
            datasetId: "ds-1",
            versionId: "v1",
          })}
          draftPrompt=""
          onClearDraft={vi.fn()}
          onClose={dismiss}
          onToggle={vi.fn()}
          onOpenReceipt={vi.fn()}
          onDataChanged={vi.fn()}
        />
      </>
    );
  }
  const view = render(renderView(false));
  const trigger = screen.getByRole("button", { name: /Copilot/ });
  trigger.focus();
  view.rerender(renderView(true));
  expect(
    screen.getByRole("dialog", { name: "Workspace copilot" }),
  ).toHaveAttribute("aria-modal", "true");
  expect(screen.getByRole("main").inert).toBe(true);
  expect(screen.getByRole("button", { name: "Close copilot" })).toHaveFocus();
  const first = screen.getByRole("link", { name: "Full page" });
  const last = screen.getByLabelText("Execution mode");
  first.focus();
  await user.tab({ shift: true });
  expect(last).toHaveFocus();
  await user.tab();
  expect(first).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(dismiss).toHaveBeenCalledOnce();
  view.rerender(renderView(false));
  expect(screen.getByRole("main").inert).toBe(false);
  expect(trigger).toHaveFocus();
});

it("blocks missing selection and sends the displayed graph dataset and version only", async () => {
  const requests: unknown[] = [];
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      if (init?.method === "POST" && typeof init.body === "string")
        requests.push(JSON.parse(init.body));
      if (url.endsWith("/messages"))
        return Promise.resolve(eventStream([agentEvent("done")]));
      if (url.endsWith("/provider"))
        return Promise.resolve(
          Response.json({ provider: "fake", model: "fake-demo" }),
        );
      return Promise.resolve(
        Response.json({
          ...conversation,
          config: { ...conversation.config, dataset_id: datasetFixture.id },
        }),
      );
    }),
  );
  const route: Route = {
    page: "kg",
    params: new URLSearchParams("dataset=stale&version=old"),
  };
  const props = {
    route,
    open: true,
    draftPrompt: "",
    onClearDraft: vi.fn(),
    onClose: vi.fn(),
    onToggle: vi.fn(),
    onOpenReceipt: vi.fn(),
    onDataChanged: vi.fn(),
  };
  const view = render(
    <CopilotDrawer
      {...props}
      summary={derivePageContext(route, datasetFixture)}
    />,
  );
  expect(screen.getByLabelText("Message")).toBeDisabled();
  expect(screen.getByRole("status")).toHaveTextContent(
    "selection is unavailable",
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText("Sensor Logs")).toBeNull();
  const summary = derivePageContext(route, datasetFixture, undefined, {
    page: "kg",
    datasetId: "ds-1",
    versionId: "revision-a",
  });
  view.rerender(<CopilotDrawer {...props} summary={summary} />);
  expect(screen.getByText("Sensor Logs")).toBeVisible();
  expect(screen.getByText("revision-a")).toBeVisible();
  expect(screen.getByRole("link", { name: "Full page" })).toHaveAttribute(
    "href",
    "#/agent?dataset=ds-1&version=revision-a",
  );
  await user.type(screen.getByLabelText("Message"), "Analyze");
  await user.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => {
    expect(requests).toHaveLength(2);
  });
  expect(requests[0]).toMatchObject({ dataset_id: "ds-1" });
  expect(requests[1]).toMatchObject({
    context: { dataset_id: "ds-1", version_id: "revision-a", selected_ids: [] },
  });
});
