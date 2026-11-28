import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";

import { completedWorkflow, pausedWorkflow } from "../../test/workflowFixtures";

import { WorkflowHistory } from "./WorkflowHistory";

it("filters saved runs by status while keeping distribution totals stable", async () => {
  const runs = [
    pausedWorkflow,
    { ...pausedWorkflow, id: "run-two" },
    { ...completedWorkflow, id: "run-three" },
  ];
  const { rerender } = render(<WorkflowHistory runs={runs} />);
  const table = screen.getByRole("table");
  const paused = screen.getByRole("button", {
    name: "Waiting for approval · 2",
  });
  await userEvent.click(paused);
  expect(paused).toHaveAttribute("aria-pressed", "true");
  expect(within(table).getAllByRole("link")).toHaveLength(2);
  expect(within(table).getAllByRole("link")[1]).toHaveAttribute(
    "href",
    "#/workflows?run=run-two",
  );
  expect(screen.getByRole("button", { name: "All runs · 3" })).toBeVisible();

  await userEvent.click(paused);
  expect(within(table).getAllByRole("link")).toHaveLength(3);
  await userEvent.click(screen.getByRole("button", { name: "Succeeded · 1" }));
  rerender(<WorkflowHistory runs={[pausedWorkflow]} />);
  expect(screen.getByRole("button", { name: "All runs · 1" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(within(table).getByRole("link")).toBeVisible();
  rerender(<WorkflowHistory runs={[]} />);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  expect(screen.getByText("No workflows have run yet.")).toBeVisible();
});
