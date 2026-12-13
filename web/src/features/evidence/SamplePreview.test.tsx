import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { sample } from "../../test/evidenceFixtures";

import { SamplePreview } from "./SamplePreview";

it("positions labels above the object and keeps top-right edge labels in the photo", () => {
  render(
    <SamplePreview
      sample={sample}
      boxes={[
        { concept: "car", bbox: [312, 521, 397, 598], width: 960, height: 640 },
        {
          concept: "person",
          bbox: [880, 0, 960, 150],
          width: 960,
          height: 640,
        },
      ]}
    />,
  );
  const car = screen.getByRole("img", { name: "Annotation: car" });
  expect(car).toHaveAttribute("data-label-side", "above");
  expect(car).toHaveAttribute("data-label-align", "start");
  expect(car).toHaveStyle({ left: "32.5%" });
  const pedestrian = screen.getByRole("img", { name: "Annotation: person" });
  expect(pedestrian).toHaveAttribute("data-label-side", "inside");
  expect(pedestrian).toHaveAttribute("data-label-align", "end");
});
