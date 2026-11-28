import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { workflow } from "../../test/workflowFixtures";

import { WorkflowCatalog } from "./WorkflowCatalog";

it("counts registered read steps and approval gates independently of tool and branch counts", async () => {
  const select = vi.fn();
  const mixed = {
    ...workflow,
    steps: [
      ...workflow.steps,
      {
        id: "write",
        type: "tool" as const,
        tool: "run_pipeline",
        arguments: {},
        next: "result",
      },
      {
        id: "batch",
        type: "parallel_tools" as const,
        calls: [{ key: "quality", tool: "get_quality", arguments: {} }],
        next: "result",
      },
    ],
  };
  render(
    <WorkflowCatalog
      definitions={[mixed]}
      readTools={new Set(["search_files"])}
      selected={workflow.id}
      busy={false}
      onSelect={select}
    />,
  );
  const toggle = screen.getByRole("button", { name: "Available workflows" });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  const card = screen.getByRole("button", { pressed: true });
  expect(within(card).getByText("5 steps")).toBeVisible();
  expect(within(card).getByText("2 read-only")).toBeVisible();
  expect(within(card).getByText("1 approval gate")).toBeVisible();
  await userEvent.click(card);
  expect(select).toHaveBeenCalledWith(workflow.id);
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveFocus();
});
