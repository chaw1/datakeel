import { render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { DeliveryPartitions } from "./DeliveryPartitions";
import { correctedSplit, originalSplit } from "./deliveryReviewFixtures";

it("compares saved partition counts by split name and distinguishes a missing baseline from a saved zero", async () => {
  const datasetId = originalSplit.dataset_id;
  const fetch = vi.fn((url: string) =>
    Promise.resolve(
      new Response(
        JSON.stringify(url.includes("/missing/") ? [] : [originalSplit]),
      ),
    ),
  );
  vi.stubGlobal("fetch", fetch);
  const { rerender } = render(
    <DeliveryPartitions
      datasetId={datasetId}
      split={correctedSplit}
      baselineId={originalSplit.version_id}
    />,
  );
  const validation = within(screen.getByRole("row", { name: /^Validation/ }));
  expect(await validation.findByRole("cell", { name: "1" })).toBeVisible();
  expect(
    validation.getAllByRole("cell").map((cell) => cell.textContent),
  ).toEqual(["1", "0"]);
  rerender(
    <DeliveryPartitions
      datasetId={datasetId}
      split={correctedSplit}
      baselineId="missing"
    />,
  );
  expect(
    await screen.findByText("This baseline has no saved delivery split."),
  ).toBeVisible();
  expect(
    validation.getAllByRole("cell").map((cell) => cell.textContent),
  ).toEqual(["—", "0"]);
});
