import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { dataset } from "../test/fixtures";

import { LibraryPage } from "./LibraryPage";
it("renders the library and dataset cards", () => {
  render(
    <LibraryPage
      datasets={[dataset]}
      loading={false}
      setRefresh={vi.fn()}
      setSelectedId={vi.fn()}
      navigate={vi.fn()}
    />,
  );
  expect(
    screen.getByRole("heading", { name: "Sample collection" }),
  ).toBeVisible();
});

it("keeps the total, announces filtered counts and returns focus after clearing", async () => {
  const user = userEvent.setup();
  render(
    <LibraryPage
      datasets={[dataset, { ...dataset, id: "alternate", name: "Journal" }]}
      loading={false}
      setRefresh={vi.fn()}
      setSelectedId={vi.fn()}
      navigate={vi.fn()}
    />,
  );
  const search = screen.getByRole("searchbox", { name: "Search datasets" });
  await user.type(search, "  JoUr  ");
  expect(screen.getByRole("status")).toHaveTextContent("1 / 2");
  expect(screen.getByRole("heading", { name: "Journal" })).toBeVisible();
  await user.type(search, "zzz-missing");
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "2 datasets",
  );
  expect(screen.getByRole("status")).toHaveTextContent("0 / 2");
  expect(
    screen.getByRole("heading", { name: "No matching datasets" }),
  ).toBeVisible();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Clear search" }));
  expect(search).toHaveFocus();
  expect(search).toHaveValue("");
  expect(screen.getAllByRole("article")).toHaveLength(2);
});

it("keeps quality and version links available across layouts and separates zero from missing", async () => {
  const user = userEvent.setup();
  const other = { ...dataset, id: "other", name: "Missing score" };
  render(
    <LibraryPage
      datasets={[dataset, other]}
      summaries={[
        { ...other, quality_score: null },
        { ...dataset, quality_score: 0 },
      ]}
      loading={false}
      setRefresh={vi.fn()}
      setSelectedId={vi.fn()}
      navigate={vi.fn()}
    />,
  );
  expect(screen.getByRole("button", { name: "List" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  for (const layout of ["Cards", "List"]) {
    await user.click(screen.getByRole("button", { name: layout }));
    expect(screen.getByRole("button", { name: layout })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByText("Not measured")).toBeVisible();
    expect(
      screen.getByRole("link", { name: /Quality score 0.0/ }),
    ).toHaveAttribute("href", "#/object/dataset/dataset-1?tab=quality");
    expect(
      screen.getAllByRole("link", { name: "Versions" })[0],
    ).toHaveAttribute("href", "#/object/dataset/dataset-1?tab=versions");
  }
});
