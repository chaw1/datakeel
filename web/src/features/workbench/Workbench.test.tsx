import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { dashboard } from "../../test/dashboardFixtures";

import { WorkbenchActivity } from "./WorkbenchActivity";
import { WorkbenchNextSteps } from "./WorkbenchNextSteps";
import { WorkbenchSummary } from "./WorkbenchSummary";

it("links KPI counts to their exact operational queues", () => {
  render(
    <WorkbenchSummary datasets={8} approvals={2} running={3} alerts={1} />,
  );
  expect(
    screen.getByRole("link", { name: "Awaiting approval: 2" }),
  ).toHaveAttribute("href", "#/approvals?status=pending");
  expect(
    screen.getByRole("link", { name: "Quality alerts: 1" }),
  ).toHaveAttribute("href", "#/quality?filter=alerts");
});

it("carries the selected dataset into an editable audit prompt and directs an empty workspace to import", () => {
  const { rerender } = render(
    <WorkbenchNextSteps datasetId="sample & / data" />,
  );
  const link = screen.getByRole("link", { name: /Audit a dataset/ });
  const query = new URLSearchParams(link.getAttribute("href")?.split("?")[1]);
  expect(query.get("dataset")).toBe("sample & / data");
  expect(query.get("prompt")).toContain("train/test leakage");
  rerender(<WorkbenchNextSteps />);
  expect(screen.getByRole("link", { name: /Audit a dataset/ })).toHaveAttribute(
    "href",
    "#/datasets",
  );
});

it("shows only successful publish receipts in recent releases", () => {
  const run = dashboard.actions[0];
  render(
    <WorkbenchActivity
      datasets={dashboard.datasets}
      actions={[
        {
          ...run,
          id: "published",
          action_type: "publish_release",
          status: "SUCCEEDED",
        },
        {
          ...run,
          id: "failed-publish",
          action_type: "publish_release",
          status: "FAILED",
        },
        {
          ...run,
          id: "ordinary-action",
          action_type: "quarantine_files",
          status: "SUCCEEDED",
        },
      ]}
    />,
  );
  const releases = screen
    .getByRole("heading", { name: "Recent releases" })
    .closest("section");
  expect(releases).not.toBeNull();
  const links = within(releases as HTMLElement).getAllByRole("link");
  expect(links).toHaveLength(1);
  expect(links[0]).toHaveAttribute(
    "href",
    "#/object/action_run/published?tab=relations",
  );
});
