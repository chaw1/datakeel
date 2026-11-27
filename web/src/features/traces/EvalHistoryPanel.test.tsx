import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import {
  baseline,
  evaluation,
  evaluationDiff,
} from "../../test/harnessFixtures";

import { EvalHistoryPanel } from "./EvalHistoryPanel";

it("shows regressions, fixes, assertions and deltas and switches the run and baseline", async () => {
  const user = userEvent.setup();
  const fetch = vi.fn((path: string) =>
    Promise.resolve(
      new Response(
        JSON.stringify(
          path.includes("/diff") ? evaluationDiff : [evaluation, baseline],
        ),
      ),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  render(<EvalHistoryPanel />);
  expect(await screen.findByText("expected read tool")).toBeVisible();
  const regressed = screen.getByRole("region", { name: "Regressed" });
  expect(within(regressed).getByText("regression")).toBeVisible();
  expect(screen.getByRole("region", { name: "Fixed" })).toHaveTextContent(
    "repaired",
  );
  expect(screen.getByText("Token delta").nextElementSibling).toHaveTextContent(
    "20",
  );
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Comparison baseline" }),
    "old",
  );
  await waitFor(() => {
    expect(fetch).toHaveBeenCalledWith(
      "/api/harness/evaluations/new%2Frun/diff?against=old",
      expect.anything(),
    );
  });
  await user.selectOptions(
    screen.getByRole("combobox", { name: "Evaluation run" }),
    "old",
  );
  await waitFor(() => {
    expect(fetch).toHaveBeenCalledWith(
      "/api/harness/evaluations/old/diff",
      expect.anything(),
    );
  });
});

it("shows empty history and first-run unknown deltas", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response("[]"))),
  );
  const view = render(<EvalHistoryPanel />);
  expect(await screen.findByText("No evaluations recorded.")).toBeVisible();
  view.unmount();
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) =>
      Promise.resolve(
        new Response(
          JSON.stringify(
            path.includes("/diff")
              ? {
                  ...evaluationDiff,
                  previous_id: null,
                  passed_delta: null,
                  token_delta: null,
                  cost_delta: null,
                  regressed: [],
                  fixed: [],
                }
              : [evaluation],
          ),
        ),
      ),
    ),
  );
  render(<EvalHistoryPanel />);
  expect(
    await screen.findByText("First run: no baseline to compare."),
  ).toBeVisible();
  expect(screen.getAllByText("N/A")).toHaveLength(3);
});

it("retries a missing baseline without showing stale comparison evidence", async () => {
  const user = userEvent.setup();
  let failed = false;
  vi.stubGlobal(
    "fetch",
    vi.fn((path: string) => {
      if (!path.includes("/diff"))
        return Promise.resolve(new Response(JSON.stringify([evaluation])));
      if (!failed) {
        failed = true;
        return Promise.resolve(
          new Response('{"detail":"Evaluation not found"}', { status: 404 }),
        );
      }
      return Promise.resolve(new Response(JSON.stringify(evaluationDiff)));
    }),
  );
  render(<EvalHistoryPanel />);
  expect(await screen.findByRole("alert")).toHaveTextContent("404");
  expect(screen.queryByText("regression")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("regression")).toBeVisible();
});
