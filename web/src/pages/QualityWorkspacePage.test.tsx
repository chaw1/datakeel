import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { dashboard } from "../test/dashboardFixtures";

import { QualityWorkspacePage } from "./QualityWorkspacePage";

it("preserves the workbench alert filter and links to the matching dataset quality", () => {
  render(<QualityWorkspacePage datasets={dashboard.datasets} alertsOnly />);
  expect(screen.getByRole("checkbox")).toBeChecked();
  expect(screen.getByText("Sample collection")).toBeVisible();
  expect(screen.queryByText("Boundary dataset")).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "History" })).toHaveAttribute(
    "href",
    "#/object/dataset/dataset-1?tab=history",
  );
  expect(screen.getByRole("link", { name: "Details" })).toHaveAttribute(
    "href",
    "#/object/dataset/dataset-1?tab=quality",
  );
});

it("separates an unmeasured dataset from a measured zero and orders the weakest score first", () => {
  const dataset = dashboard.datasets[0];
  render(
    <QualityWorkspacePage
      datasets={[
        {
          ...dataset,
          id: "unknown",
          name: "Awaiting analysis",
          quality_score: null,
        },
        { ...dataset, id: "boundary", name: "Boundary", quality_score: 60 },
        { ...dataset, id: "zero", name: "Measured zero", quality_score: 0 },
      ]}
      alertsOnly={false}
    />,
  );
  const rows = screen.getAllByRole("row").slice(1);
  expect(within(rows[0]).getByRole("rowheader")).toHaveTextContent(
    "Measured zero",
  );
  expect(within(rows[0]).getByRole("meter")).toHaveAttribute("value", "0");
  expect(within(rows[2]).queryByRole("meter")).not.toBeInTheDocument();
  expect(within(rows[2]).getByText("Not measured")).toBeVisible();
});

it("gives an empty workspace an import step without claiming that its quality was checked", () => {
  render(<QualityWorkspacePage datasets={[]} alertsOnly={false} />);
  expect(
    screen.getByRole("heading", { name: "No datasets to inspect yet" }),
  ).toBeVisible();
  expect(screen.queryByText("No quality alerts.")).not.toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "Open data library" }),
  ).toHaveAttribute("href", "#/datasets");
  expect(screen.getByRole("tablist", { hidden: true })).not.toBeVisible();
});
