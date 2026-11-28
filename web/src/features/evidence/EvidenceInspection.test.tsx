import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { I18nContext, translator } from "../../i18n/context";
import { mention, sample } from "../../test/evidenceFixtures";

import { EvidenceFilterPills } from "./EvidenceFilterPills";
import { EvidenceInspector } from "./EvidenceInspector";
import { EvidenceOverview } from "./EvidenceOverview";
import { initialFilters } from "./query";
import { SamplePreview } from "./SamplePreview";

it("zooms the shared image and annotation canvas, compares the original and restores overlays", async () => {
  const user = userEvent.setup();
  const { container } = render(
    <EvidenceInspector
      sample={sample}
      activeConcept="person"
      onHover={vi.fn()}
      onOpenGraph={vi.fn()}
    />,
  );
  const canvas = container.querySelector(".evidence-zoom-canvas");
  expect(screen.getByRole("button", { name: "Zoom out" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Zoom in" }));
  expect(canvas).toHaveStyle({ width: "150%" });
  expect(screen.getByRole("img", { name: "Annotation: person" })).toHaveClass(
    "is-linked",
  );
  await user.click(screen.getByRole("button", { name: "Original" }));
  expect(
    screen.queryByRole("img", { name: "Annotation: person" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("img", { name: sample.filename })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Annotations" }));
  expect(screen.getByRole("img", { name: "Annotation: person" })).toHaveStyle({
    left: "10%",
    width: "50%",
  });
  for (let i = 0; i < 3; i += 1)
    await user.click(screen.getByRole("button", { name: "Zoom in" }));
  expect(canvas).toHaveStyle({ width: "300%" });
  expect(screen.getByRole("button", { name: "Zoom in" })).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Fit image" }));
  expect(canvas).toHaveStyle({ width: "100%" });
});

it("replaces failed image requests with the unavailable state and removes overlays", () => {
  render(<SamplePreview sample={sample} />);
  fireEvent.error(screen.getByRole("img", { name: sample.filename }));
  expect(screen.getByRole("img", { name: "Image unavailable" })).toBeVisible();
  expect(
    screen.queryByRole("img", { name: "Annotation: person" }),
  ).not.toBeInTheDocument();
});

it.each(["en", "zh"] as const)(
  "keeps page assertion totals and candidate counts distinct in %s",
  (locale) => {
    render(
      <I18nContext.Provider
        value={{ locale, t: translator(locale), setLocale: vi.fn() }}
      >
        <EvidenceOverview
          items={[
            {
              ...sample,
              assertions: [
                {
                  ...mention,
                  status: "accepted",
                  object: { concept: "person", value: "present" },
                },
                {
                  ...mention,
                  id: "absent",
                  status: "rejected",
                  object: { concept: "person", value: "absent" },
                },
                {
                  ...mention,
                  id: "unknown",
                  status: "candidate",
                  object: { concept: "person", value: "unknown" },
                },
              ],
            },
          ]}
        />
      </I18nContext.Provider>,
    );
    expect(screen.getByRole("region")).toHaveAccessibleName(
      locale === "en" ? "Assertions on this page" : "本页断言",
    );
    expect(
      screen.getByText(
        locale === "en" ? "1 candidate to review" : "1 条候选待审",
      ),
    ).toBeVisible();
    for (const definition of screen.getAllByRole("definition"))
      expect(definition).toHaveTextContent("1");
  },
);

it("removes only the selected filter and keeps its predicate state visible", async () => {
  const user = userEvent.setup();
  const change = vi.fn();
  const value = {
    ...initialFilters,
    concept: "person",
    presence: "unknown" as const,
    split: "val" as const,
  };
  render(<EvidenceFilterPills value={value} onChange={change} />);
  const filters = screen.getByLabelText("Active filters");
  expect(
    within(filters).getByRole("button", { name: "Remove Caption concept" }),
  ).toHaveTextContent("Person / pedestrian · Unknown");
  await user.click(
    within(filters).getByRole("button", { name: "Remove Sample split" }),
  );
  expect(change).toHaveBeenLastCalledWith({ ...value, split: "" });
});
