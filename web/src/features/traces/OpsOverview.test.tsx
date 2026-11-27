import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { ops } from "../../test/harnessFixtures";

import { OpsOverview } from "./OpsOverview";

it("loads scoped operational KPIs and tool reliability with measured latency", async () => {
  const fetch = vi.fn(() => Promise.resolve(new Response(JSON.stringify(ops))));
  vi.stubGlobal("fetch", fetch);
  render(<OpsOverview conversationId="session/one" />);
  expect(await screen.findByText("30%")).toBeVisible();
  const row = screen.getByRole("row", { name: /read/ });
  expect(within(row).getByText("25%")).toBeVisible();
  expect(within(row).getByText("12.0")).toBeVisible();
  expect(within(row).getByText("30.0")).toBeVisible();
  expect(
    screen.getByText("LoopGuard blocks").nextElementSibling,
  ).toHaveTextContent("2");
  expect(fetch).toHaveBeenCalledWith(
    "/api/harness/ops?conversation_id=session%2Fone",
    expect.anything(),
  );
});

it("retries failures and presents empty tool evidence with a finite zero ratio", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(
        new Response('{"detail":"Unavailable"}', { status: 500 }),
      )
      .mockResolvedValue(
        new Response(
          JSON.stringify({
            ...ops,
            cache: { ...ops.cache, cache_hit_ratio: 0 },
            tools: [],
          }),
        ),
      ),
  );
  render(<OpsOverview conversationId="" />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Unavailable");
  await user.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No tool calls recorded.")).toBeVisible();
  expect(screen.getByText("0%")).toBeVisible();
});
