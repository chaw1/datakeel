import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import { ontology } from "../test/actionFixtures";

import App from "./App";

function pendingChunk() {
  let resolve!: () => void;
  const promise = new Promise<void>((done) => {
    resolve = done;
  });
  return { wait: vi.fn(() => promise), finish: resolve };
}

beforeEach(() => {
  vi.stubGlobal("fetch", (path: string) =>
    Promise.resolve(Response.json(path === "/api/ontology" ? ontology : [])),
  );
});

it("keeps the shell interactive while loading a deep link, then renders its filter", async () => {
  const chunk = pendingChunk();
  vi.doMock(import("../pages/QualityWorkspacePage"), async (importPage) => {
    await chunk.wait();
    return importPage();
  });
  window.history.replaceState(null, "", "/#/quality?filter=alerts");
  const user = userEvent.setup();
  render(<App />);
  const main = within(screen.getByRole("main"));
  const status = main.getByRole("status");
  expect(status).toHaveTextContent("Loading data…");
  await user.click(screen.getByRole("button", { name: "Collapse sidebar" }));
  expect(screen.getByRole("button", { name: "Expand sidebar" })).toHaveFocus();
  expect(status).toBeVisible();

  chunk.finish();
  expect(
    await main.findByRole("checkbox", { name: "Quality below 60" }),
  ).toBeChecked();
  expect(status).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Expand sidebar" })).toHaveFocus();
});

it("requests workflows on navigation and keeps the workbench visible until the module arrives", async () => {
  const chunk = pendingChunk();
  vi.doMock(import("../pages/WorkflowsPage"), async (importPage) => {
    await chunk.wait();
    return importPage();
  });
  const user = userEvent.setup();
  render(<App />);
  const main = within(screen.getByRole("main"));
  const workbench = await main.findByRole("heading", {
    level: 1,
    name: /Workbench/,
  });
  expect(chunk.wait).not.toHaveBeenCalled();

  await user.click(screen.getByRole("link", { name: "Workflows" }));
  await waitFor(() => {
    expect(chunk.wait).toHaveBeenCalledOnce();
  });
  expect(workbench).toBeVisible();
  expect(main.queryByRole("status")).not.toBeInTheDocument();

  chunk.finish();
  expect(
    await main.findByText("No workflow definitions are available."),
  ).toBeVisible();
  expect(
    main.getByRole("heading", { level: 1, name: "Workflows" }),
  ).toBeVisible();
  expect(workbench).not.toBeInTheDocument();
});

it("offers a retry when a route module fails and can still navigate to the workbench", async () => {
  vi.doMock(import("../pages/RunsPage"), () => {
    throw new TypeError("Failed to fetch dynamically imported module");
  });
  window.history.replaceState(null, "", "/#/runs");
  const user = userEvent.setup();
  render(<App />, { onCaughtError: vi.fn() });
  const main = within(screen.getByRole("main"));
  const alert = await main.findByRole("alert");
  expect(alert).toHaveTextContent("Could not load the workspace.");
  expect(within(alert).getByRole("button", { name: "Retry" })).toBeEnabled();

  const nav = screen.getByRole("navigation", { name: "Main navigation" });
  await user.click(within(nav).getByRole("link", { name: "Workbench" }));
  expect(
    await main.findByRole("heading", { level: 1, name: /Workbench/ }),
  ).toBeVisible();
  expect(main.queryByRole("alert")).not.toBeInTheDocument();
});
