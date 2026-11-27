import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { CopilotQuickPrompts } from "./CopilotQuickPrompts";
import { derivePageContext } from "./pageContext";

import type { Route } from "../../app/routing";

it("changes suggestions with the page and dispatches prompt text and execution mode", async () => {
  const route: Route = {
    page: "datasets",
    params: new URLSearchParams("dataset=ds-1"),
  };
  const props = {
    summary: derivePageContext(route),
    onSend: vi.fn(),
    busy: false,
  };
  const user = userEvent.setup();
  const { rerender } = render(<CopilotQuickPrompts {...props} route={route} />);
  expect(screen.getByRole("button", { name: "Inspect dataset" })).toBeVisible();
  rerender(
    <CopilotQuickPrompts {...props} route={{ ...route, page: "quality" }} />,
  );
  expect(screen.queryByRole("button", { name: "Inspect dataset" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Plan quality rules" }));
  expect(props.onSend).toHaveBeenCalledWith(
    "Prepare validation rules for the current dataset without executing changes.",
    "plan",
  );
  rerender(<CopilotQuickPrompts {...props} busy route={route} />);
  expect(
    screen.getByRole("button", { name: "Inspect dataset" }),
  ).toBeDisabled();
});
