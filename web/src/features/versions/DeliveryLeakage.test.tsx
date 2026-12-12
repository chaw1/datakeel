import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { DeliveryLeakage } from "./DeliveryLeakage";
import { matched, original, originalSplit } from "./deliveryReviewFixtures";

it("places training first even when the test sample is reported first and excludes the correct asset", async () => {
  const user = userEvent.setup();
  const onExclude = vi.fn();
  const report = {
    ...matched,
    pairs: matched.pairs.map((signal) => ({
      ...signal,
      left_id: "sample-c",
      left_split: "test" as const,
      right_id: "sample-a",
      right_split: "train" as const,
    })),
  };
  render(
    <DeliveryLeakage
      report={report}
      split={originalSplit}
      version={original}
      excluded={new Set(["sample-c"])}
      onExclude={onExclude}
    />,
  );
  const [train, test] = screen.getAllByRole("article");
  expect(train).toHaveAccessibleName("train/scene-one.png");
  expect(test).toHaveAccessibleName("test/scene-two.png");
  expect(within(train).getByRole("checkbox")).not.toBeChecked();
  expect(within(test).getByRole("checkbox")).toBeChecked();
  await user.click(within(test).getByRole("checkbox"));
  expect(onExclude).toHaveBeenCalledWith("sample-c", false);
  expect(report.pairs[0].left_id).toBe("sample-c");
});
