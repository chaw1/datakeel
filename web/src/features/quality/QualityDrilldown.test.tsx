import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { I18nContext, translator } from "../../i18n/context";
import { file, quality } from "../../test/fixtures";

import Quality from "./Quality";
import { QualityScore } from "./QualityScore";

const assessment = {
  ...quality,
  dimensions: {
    ...quality.dimensions,
    uniqueness: {
      score: 42,
      included: true,
      weight: 20,
      details: { media_duplicate_files: [file.id] },
    },
    consistency: {
      score: 70,
      included: true,
      weight: 20,
      details: { passed: 1, total: 2 },
    },
    distribution: {
      score: 80,
      included: true,
      weight: 20,
      details: { counts: { image: 1, text: 1 } },
    },
  },
  issues: [
    ...quality.issues,
    {
      dimension: "uniqueness",
      severity: "critical",
      message: "Recorded duplicate",
    },
  ],
};

it.each(["en", "zh"] as const)(
  "drills from the weakest dimension to recorded files and dataset evidence in %s",
  async (locale) => {
    const user = userEvent.setup();
    render(
      <I18nContext.Provider
        value={{ locale, t: translator(locale), setLocale: vi.fn() }}
      >
        <Quality quality={assessment} datasetId="dataset & 1" files={[file]} />
      </I18nContext.Provider>,
    );
    expect(screen.getAllByRole("meter")).toHaveLength(5);
    const target = locale === "en" ? "Start with Uniqueness" : "从唯一性开始";
    await user.click(screen.getByRole("button", { name: target }));
    expect(screen.getByText("Recorded duplicate")).toBeVisible();
    expect(screen.queryByText("One small file")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: file.filename })).toHaveAttribute(
      "href",
      "#/object/file/file-1?tab=quality&dataset=dataset+%26+1",
    );
    expect(
      screen.getByRole("link", {
        name: locale === "en" ? "Inspect dataset evidence" : "检查数据集证据",
      }),
    ).toHaveAttribute(
      "href",
      "#/object/dataset/dataset%20%26%201?tab=evidence",
    );
    await user.click(
      screen.getByRole("button", {
        name: locale === "en" ? "All findings" : "全部发现",
      }),
    );
    expect(screen.getByText("One small file")).toBeVisible();
  },
);

it("keeps excluded annotation separate from a measured zero and shows aggregate evidence honestly", async () => {
  const user = userEvent.setup();
  render(<Quality quality={quality} />);
  expect(
    screen.queryByRole("meter", { name: "Annotation score" }),
  ).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Completeness" }));
  expect(
    screen.getByText(/This measurement summarizes the dataset/),
  ).toBeVisible();
  expect(
    screen.queryByRole("link", { name: file.filename }),
  ).not.toBeInTheDocument();
});

it("preserves source navigation when embedded by the existing dataset archive", () => {
  window.history.replaceState(
    null,
    "",
    "#/object/dataset/archive%20sample?tab=quality",
  );
  render(<Quality quality={quality} />);
  expect(
    screen.getByRole("link", { name: "Inspect source files" }),
  ).toHaveAttribute("href", "#/object/dataset/archive%20sample?tab=files");
  expect(
    screen.getByRole("link", { name: "Inspect dataset evidence" }),
  ).toHaveAttribute("href", "#/object/dataset/archive%20sample?tab=evidence");
});

it("distinguishes unmeasured and zero scores and clamps only the gauge geometry", () => {
  const { rerender, container } = render(<QualityScore quality={null} />);
  expect(screen.queryByRole("meter")).not.toBeInTheDocument();
  rerender(<QualityScore quality={{ ...quality, total: 0 }} />);
  expect(screen.getByRole("meter")).toHaveAttribute("value", "0");
  expect(within(container).getByText("0.0")).toBeVisible();
  rerender(<QualityScore quality={{ ...quality, total: 110 }} />);
  expect(screen.getByRole("meter")).toHaveAttribute("value", "100");
  expect(container.querySelector(".quality-gauge-value")).toHaveAttribute(
    "stroke-dasharray",
    "100 100",
  );
});
