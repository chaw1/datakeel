import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { dataset } from "../../test/fixtures";

import { LibraryItem } from "./LibraryItem";

it("opens the correct archive from the keyboard and preserves encoded IDs in direct links", async () => {
  const user = userEvent.setup();
  const item = {
    ...dataset,
    id: "archive 1/2",
    metadata: { description: "Unprocessed scenes" },
  };
  const onSelect = vi.fn();
  render(<LibraryItem item={item} score={undefined} onSelect={onSelect} />);
  expect(screen.getByText("Unprocessed scenes")).toBeVisible();
  expect(screen.queryByText("Not measured")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "History" })).toHaveAttribute(
    "href",
    "#/object/dataset/archive%201%2F2?tab=history",
  );
  await user.tab();
  expect(screen.getByRole("button", { name: item.name })).toHaveFocus();
  await user.keyboard("{Enter}");
  expect(onSelect).toHaveBeenCalledWith(item.id);
  expect(window.location.hash).toBe(
    "#/object/dataset/archive%201%2F2?tab=facts",
  );
});
