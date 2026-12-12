import { render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { dataset } from "../../test/fixtures";

import { readObjectTarget } from "./navigation";
import { ObjectPage } from "./ObjectPage";
import { mockObjects } from "./testFixtures";

it("separates frequent dataset links from task groups and resets detail anchors on navigation", async () => {
  mockObjects();
  HTMLElement.prototype.scrollIntoView = vi.fn();
  render(
    <ObjectPage
      target={{
        kind: "dataset",
        id: dataset.id,
        tab: "facts",
        eventId: "event-1",
        relation: "derived",
        section: "source-record",
      }}
    />,
  );
  const nav = within(
    await screen.findByRole("navigation", { name: "Object archive" }),
  );
  expect(nav.getAllByRole("link")).toHaveLength(11);
  const common = within(nav.getByRole("group", { name: "Dataset overview" }));
  expect(common.getAllByRole("link").map((link) => link.textContent)).toEqual([
    "Facts",
    "Files",
    "Versions",
    "Quality",
    "Evidence",
  ]);
  expect(common.getByRole("link", { name: "Facts" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const history = within(nav.getByRole("group", { name: "Trace" })).getByRole(
    "link",
    { name: "History" },
  );
  expect(readObjectTarget(history.getAttribute("href") ?? "")).toMatchObject({
    kind: "dataset",
    id: dataset.id,
    tab: "history",
    eventId: undefined,
    relation: undefined,
    section: undefined,
  });
  expect(screen.getAllByText(dataset.name)).toHaveLength(1);
});
