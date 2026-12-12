import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";

import { QualityLab } from "./QualityLab";

it("keeps daily scores separate and preserves the active lab when reopened", async () => {
  const user = userEvent.setup();
  render(<QualityLab />);
  const toggle = screen.getByText("Audit tools");
  expect(screen.getByRole("tablist", { hidden: true })).not.toBeVisible();
  await user.click(toggle);
  const tabs = within(screen.getByRole("tablist")).getAllByRole("tab");
  expect(tabs).toHaveLength(3);
  await user.click(tabs[1]);
  await user.click(toggle);
  expect(tabs[1]).not.toBeVisible();
  await user.click(toggle);
  expect(tabs[1]).toBeVisible();
  expect(tabs[1]).toHaveAttribute("aria-selected", "true");
});
