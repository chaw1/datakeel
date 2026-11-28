import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { actionPlan } from "../../../test/actionFixtures";

import { ReviewEntry } from "./ReviewEntry";

const pair = { before: "old", after: "new" };
const params = {
  dataset_id: "d",
  version_id: "new",
  delivery_review: { baseline_version_id: "old", split_id: "split" },
};
const bound = {
  ...actionPlan,
  id: "bound / plan",
  action_type: "publish_release",
  canonical_params: params,
};

it("only hands a matching pending delivery plan to the approval page and rereads on reopen", async () => {
  const candidates = vi.fn();
  const read = vi.fn((_path: string, init: RequestInit) => {
    expect(init.method).toBe("GET");
    return Promise.resolve(
      new Response(
        JSON.stringify([
          bound,
          {
            ...bound,
            id: "standalone",
            canonical_params: { ...params, delivery_review: null },
          },
          {
            ...bound,
            id: "foreign",
            canonical_params: { ...params, dataset_id: "other" },
          },
          {
            ...bound,
            id: "other baseline",
            canonical_params: {
              ...params,
              delivery_review: { baseline_version_id: "other" },
            },
          },
          {
            ...bound,
            id: "other version",
            canonical_params: { ...params, version_id: "other" },
          },
          { ...bound, id: "expired", expires_at: "2000-01-01" },
          { ...bound, id: "no digest", plan_digest: "" },
          { ...bound, id: "resolved", status: "EXECUTED" },
          { ...bound, id: "delete", action_type: "delete_files" },
        ]),
      ),
    );
  });
  vi.stubGlobal("fetch", read);
  render(<ReviewEntry datasetId="d" pair={pair} onCandidate={candidates} />);
  expect(read).not.toHaveBeenCalled();
  const user = userEvent.setup();
  const entry = screen.getByRole("button", { name: "Find approval entry" });
  await user.click(entry);
  const link = await screen.findByRole("link");
  expect(link).toHaveAttribute("href", "#/approvals?plan=bound+%2F+plan");
  await user.click(entry);
  read.mockResolvedValueOnce(new Response("[]"));
  await user.click(entry);
  await user.click(
    await screen.findByRole("button", { name: "Review candidate new" }),
  );
  expect(candidates).toHaveBeenCalledWith(pair);
  expect(read.mock.calls.map(([path]) => path)).toEqual([
    "/api/approvals",
    "/api/approvals",
  ]);
});
