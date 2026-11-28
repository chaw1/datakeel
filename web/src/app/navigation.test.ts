import { expect, it } from "vitest";

import { findNavLocation, navGroups } from "./navigation";
import { readRoute } from "./routing";

it("places every primary module in exactly one of the three task lanes", () => {
  expect(navGroups.map((group) => group.items.map((item) => item.id))).toEqual([
    [
      "workbench",
      "datasets",
      "evidence",
      "quality",
      "labeling",
      "quality-rules",
      "catalog",
      "data-assets",
      "standards",
      "custom-operators",
    ],
    ["ask", "kg", "ontology"],
    ["agent", "approvals", "workflows", "traces", "runs", "memory"],
  ]);
});

it.each(
  navGroups.flatMap((group) =>
    group.items.map((item) => ({ page: item.id, group: group.id })),
  ),
)("keeps the $page deep link and its lane mapping", ({ page, group }) => {
  window.history.replaceState(null, "", `#/${page}`);
  expect(readRoute().page).toBe(page);
  expect(findNavLocation(page)?.groupId).toBe(group);
});

it.each(["tasks", "action-runs"] as const)(
  "keeps legacy %s routes in the agents lane",
  (page) => {
    window.history.replaceState(null, "", `#/${page}`);
    expect(readRoute().page).toBe("runs");
    expect(findNavLocation(page)?.groupId).toBe("agentsGroup");
  },
);
