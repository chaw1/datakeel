import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { PlannerProgressBar } from "./PlannerProgressBar";

it("announces the current planning stage and advances an accessible progress bar", () => {
  const view = render(<PlannerProgressBar stage="parse" />);
  expect(screen.getByRole("status")).toHaveTextContent("Understanding request");
  expect(screen.getByRole("progressbar")).toHaveAttribute("value", "2");
  view.rerender(<PlannerProgressBar stage="ready" />);
  expect(screen.getByRole("status")).toHaveTextContent("Ready");
  expect(screen.getByRole("progressbar")).toHaveAttribute("value", "6");
});
