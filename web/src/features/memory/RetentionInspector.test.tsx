import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { I18nProvider } from "../../i18n/I18nProvider";

import { RetentionInspector } from "./RetentionInspector";

import type { Inspection, RetentionPoint } from "./RetentionInspectorApi";

const point: RetentionPoint = {
  day: 0,
  ephemeral: 1,
  standard: 1,
  durable: 1,
  before_strength: 1,
  strength: 1,
  before_level: "ephemeral",
  level: "ephemeral",
};

function respond(result: Partial<Inspection> = {}) {
  const response: Inspection = {
    veto: true,
    reason: "polarity",
    points: [
      point,
      {
        ...point,
        day: 1,
        before_strength: 0.794,
        strength: 1.676,
        level: "standard",
        ephemeral: 0.794,
        standard: 0.952,
        durable: 0.989,
      },
    ],
    transitions: [
      {
        day: 1,
        cause: "use",
        from_level: "ephemeral",
        to_level: "standard",
        before_strength: 1.344,
        strength: 1.676,
      },
    ],
    ...result,
  };
  const fetch = vi
    .fn<(path: string, init: RequestInit) => Promise<Response>>()
    .mockImplementation(() => Promise.resolve(Response.json(response)));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function postedBody(init: RequestInit): unknown {
  return typeof init.body === "string" ? JSON.parse(init.body) : null;
}

it.each([
  [
    "Run English example",
    "The monthly report includes refunded orders.",
    "The monthly report excludes refunded orders.",
  ],
  [
    "Run Chinese example",
    "月度报告允许导出退款订单。",
    "月度报告禁止导出退款订单。",
  ],
])(
  "runs the selected opposing statements with a single click (%s)",
  async (button, left, right) => {
    const fetch = respond();
    render(<RetentionInspector />);
    expect(fetch).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: button }));
    expect(fetch).toHaveBeenCalledTimes(1);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("/api/memory/retention/inspect");
    expect(init.method).toBe("POST");
    expect(postedBody(init)).toEqual({
      left: { content: left },
      right: { content: right },
      days: 60,
      initial_level: "ephemeral",
      initial_strength: 1,
      use_days: [1, 1, 4],
    });
    expect(
      screen.getByRole("textbox", { name: "First statement" }),
    ).toHaveValue(left);
    expect(await screen.findByRole("status")).toHaveTextContent("Merge vetoed");
    expect(screen.getByText("polarity").tagName).toBe("MARK");
    expect(
      screen.getByRole("img", { name: "Strength over time" }),
    ).toBeVisible();
    const transitions = within(
      screen.getByRole("table", { name: "Tier changes" }),
    );
    expect(transitions.getByRole("rowheader", { name: "Day 1" })).toBeVisible();
    expect(transitions.getByText("Ephemeral · 1.344")).toBeVisible();
    expect(transitions.getByText("Standard · 1.676")).toBeVisible();
    const values = within(screen.getByLabelText("Strength on day 1"));
    expect(values.getByText("Ephemeral · 3-day half-life")).toBeVisible();
    expect(values.getByText("Standard · 14-day half-life")).toBeVisible();
    expect(values.getByText("Durable · 60-day half-life")).toBeVisible();
    fireEvent.change(screen.getByRole("slider"), { target: { value: "0" } });
    expect(
      within(screen.getByLabelText("Strength on day 0")).getByText(
        "Ephemeral · 1",
      ),
    ).toBeVisible();
  },
);

it("submits custom statements and simulation settings and clears outdated results when edited", async () => {
  const fetch = respond({
    veto: false,
    reason: null,
    transitions: [],
    points: [point, { ...point, day: 1 }],
  });
  render(<RetentionInspector />);
  const change = (name: string, value: string) =>
    fireEvent.change(screen.getByLabelText(name), { target: { value } });
  change("First statement", "The square has equal sides.");
  change("Second statement", "The square has equal sides.");
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "Starting tier" }),
    "durable",
  );
  change("Starting strength", "2.25");
  change("Duration in days", "1");
  change("Successful use days", "0，1");
  await userEvent.click(
    screen.getByRole("button", { name: "Inspect candidates" }),
  );
  expect(await screen.findByRole("status")).toHaveTextContent(
    "No conflict detected",
  );
  expect(
    screen.getByText("The memory stayed in its starting tier."),
  ).toBeVisible();
  expect(postedBody(fetch.mock.calls[0][1])).toEqual({
    left: { content: "The square has equal sides." },
    right: { content: "The square has equal sides." },
    days: 1,
    initial_level: "durable",
    initial_strength: 2.25,
    use_days: [0, 1],
  });
  change("Successful use days", "2");
  expect(screen.queryByRole("status")).not.toBeInTheDocument();
  await userEvent.click(
    screen.getByRole("button", { name: "Inspect candidates" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("0 to 1");
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("names a conflicting fact field and reports request failures without showing stale curves", async () => {
  const fetch = respond({ reason: "slot:value" });
  localStorage.setItem("datakeel.locale", "zh");
  render(
    <I18nProvider>
      <RetentionInspector />
    </I18nProvider>,
  );
  const first = screen.getByRole("textbox", { name: "第一条陈述" });
  const second = screen.getByRole("textbox", { name: "第二条陈述" });
  const fact = { subject: "plan", predicate: "retention", value: 30 };
  fireEvent.change(first, { target: { value: JSON.stringify(fact) } });
  fireEvent.change(second, {
    target: { value: JSON.stringify({ ...fact, value: 90 }) },
  });
  const submit = screen.getByRole("button", { name: "运行检查" });
  await userEvent.click(submit);
  expect(await screen.findByRole("status")).toHaveTextContent("已否决合并");
  expect(screen.getByText("value").tagName).toBe("MARK");
  fetch.mockImplementationOnce(() =>
    Promise.resolve(
      Response.json({ detail: "Invalid input" }, { status: 422 }),
    ),
  );
  await userEvent.click(submit);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "422 Invalid input",
  );
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
  expect(second).toHaveValue(JSON.stringify({ ...fact, value: 90 }));
});

it("shows each tier crossing when several uses promote twice on the same day", async () => {
  respond({
    points: [
      { ...point, level: "durable", strength: 2.3 },
      { ...point, day: 1, level: "durable", strength: 2.27 },
    ],
    transitions: [
      {
        day: 0,
        cause: "use",
        from_level: "ephemeral",
        to_level: "standard",
        before_strength: 1.5,
        strength: 1.8,
      },
      {
        day: 0,
        cause: "use",
        from_level: "standard",
        to_level: "durable",
        before_strength: 2.09,
        strength: 2.23,
      },
    ],
  });
  render(<RetentionInspector />);
  await userEvent.click(
    screen.getByRole("button", { name: "Inspect candidates" }),
  );
  const changes = within(
    await screen.findByRole("table", { name: "Tier changes" }),
  );
  const rows = changes.getAllByRole("row").slice(1);
  expect(rows).toHaveLength(2);
  expect(rows[0]).toHaveTextContent("Ephemeral · 1.5");
  expect(rows[1]).toHaveTextContent("Durable · 2.23");
});
