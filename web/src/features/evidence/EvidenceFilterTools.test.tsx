import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { EvidenceFilters } from "./EvidenceFilters";
import { EvidenceSlices } from "./EvidenceSlices";
import { initialFilters } from "./query";

const button = (name: string) => screen.getByRole("button", { name });

it("lets composition and the slice editor consume Escape before the mobile filter group", async () => {
  const user = userEvent.setup();
  render(
    <EvidenceFilters value={initialFilters} onChange={vi.fn()}>
      <EvidenceSlices
        datasetId="dataset-1"
        filters={initialFilters}
        onLoad={vi.fn()}
      />
    </EvidenceFilters>,
  );
  const toggle = button("Filters and sorting");
  Object.defineProperty(toggle, "offsetWidth", {
    value: 340,
    configurable: true,
  });
  await user.click(toggle);
  await user.click(button("Saved slices"));
  await user.click(button("Save current query"));
  const input = screen.getByRole("textbox", { name: "Slice name" });
  fireEvent.compositionStart(input);
  fireEvent.keyDown(input, { key: "Escape" });
  expect(input).toHaveFocus();
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  fireEvent.compositionEnd(input);
  await user.keyboard("{Escape}");
  expect(
    screen.queryByRole("textbox", { name: "Slice name" }),
  ).not.toBeInTheDocument();
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  await user.keyboard("{Escape}");
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(toggle).toHaveFocus();
});
