import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { actionPlan, actionRun } from "../../test/actionFixtures";
import { evidenceResult, sample } from "../../test/evidenceFixtures";

import { EvidenceExplorer } from "./EvidenceExplorer";
import { exampleFilters } from "./query";
import { saveSlice } from "./sliceStore";

const second = {
  ...sample,
  filename: "val/second.png",
  asset_ref: { ...sample.asset_ref, asset_id: "image-2" },
};
const result = { ...evidenceResult, items: [sample, second], total: 2 };
const sign = "Approve and delete files";
const button = (name: string) => screen.getByRole("button", { name });
const checkbox = (file = sample) =>
  screen.getByRole("checkbox", { name: `Select ${file.filename}` });
const review = () => screen.getByRole("link", { name: /Review approval/ });

function deferred() {
  let finish!: (response: Response) => void;
  const response = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  return {
    response,
    finish: (value: unknown) =>
      act(async () => {
        finish(Response.json(value));
        await Promise.resolve();
      }),
  };
}

async function setup(
  options: { prepare?: Promise<Response>; execute?: Promise<Response> } = {},
) {
  const user = userEvent.setup();
  const calls: string[] = [];
  let prepared = 0;
  vi.stubGlobal("fetch", (path: string) => {
    if (path === "/api/evidence/query")
      return Promise.resolve(Response.json(result));
    calls.push(path);
    if (!options.prepare && path.endsWith("/quarantine_files/prepare")) {
      prepared++;
      return Promise.resolve(
        Response.json({
          ...actionPlan,
          id: `auto-${String(prepared)}`,
          reversible: true,
          external: false,
          action_type: "quarantine_files",
        }),
      );
    }
    if (path.startsWith("/api/actions/auto-") && path.endsWith("/execute"))
      return Promise.resolve(
        Response.json({
          ...actionRun,
          id: `receipt-${String(prepared)}`,
          plan_id: `auto-${String(prepared)}`,
        }),
      );

    if (path.endsWith("/prepare")) {
      prepared++;
      if (prepared === 1)
        return options.prepare ?? Promise.resolve(Response.json(actionPlan));
      return Promise.resolve(
        Response.json({ ...actionPlan, id: "plan-2", plan_digest: "another" }),
      );
    }
    if (path.startsWith("/api/approvals/"))
      return Promise.resolve(
        Response.json({ ...actionPlan, status: "APPROVED" }),
      );
    if (path.endsWith("/execute"))
      return options.execute ?? Promise.resolve(Response.json(actionRun));
    throw new Error(`Unexpected path ${path}`);
  });
  saveSlice(sample.dataset_id, "Review", exampleFilters);
  const view = render(
    <EvidenceExplorer
      datasetId={sample.dataset_id}
      onDataChanged={vi.fn()}
      onOpenReceipt={vi.fn()}
    />,
  );
  await user.click(
    await screen.findByRole("checkbox", { name: `Select ${sample.filename}` }),
  );
  return { user, calls, view };
}

it.each(["clear", "rows", "slice"])(
  "locks an old signature after a selection change via %s",
  async (method) => {
    const { user, calls } = await setup();
    await user.click(button("Delete selection"));
    expect(await screen.findByRole("button", { name: sign })).toBeEnabled();
    if (method === "slice") {
      await user.click(button("Saved slices"));
      await user.selectOptions(
        screen.getByRole("combobox", { name: "Saved slice" }),
        "Review",
      );
      await user.click(button("Load slice"));
    } else if (method === "clear") {
      await user.click(button("Clear selection"));
    } else {
      await user.click(checkbox());
    }
    await user.click(checkbox(second));
    expect(review()).toHaveAttribute("href", "#/approvals?plan=plan-1");
    expect(screen.getByText(/earlier selection/)).toBeVisible();
    expect(button(sign)).toBeDisabled();
    expect(button("Return")).toBeDisabled();
    await user.click(button(sign));
    await user.click(button("Return"));
    expect(calls).toEqual(["/api/actions/delete_files/prepare"]);
  },
);

it("links to a late approval without attaching it to newly checked rows", async () => {
  const pending = deferred();
  const { user, calls } = await setup({ prepare: pending.response });
  await user.click(button("Delete selection"));
  await user.click(checkbox());
  await user.click(checkbox(second));
  await pending.finish(actionPlan);
  expect(review()).toHaveAttribute("href", "#/approvals?plan=plan-1");
  expect(screen.queryByRole("button", { name: sign })).toBeNull();
  expect(checkbox(second)).toBeChecked();
  expect(calls).toEqual(["/api/actions/delete_files/prepare"]);
});

it.each(["change", "leave"])(
  "does not start a reversible execution after the user opts to %s",
  async (action) => {
    const pending = deferred();
    const { user, calls, view } = await setup({ prepare: pending.response });
    await user.click(button("Quarantine selection"));
    if (action === "change") await user.click(checkbox(second));
    else view.unmount();
    await pending.finish({
      ...actionPlan,
      action_type: "quarantine_files",
      reversible: true,
    });
    if (action === "change")
      expect(screen.getByRole("alert")).toHaveTextContent("did not run");
    expect(calls).toEqual(["/api/actions/quarantine_files/prepare"]);
  },
);

it.each(["slice", "another plan"])(
  "keeps the receipt of an already approved execution after switching to %s",
  async (destination) => {
    const execution = deferred();
    const { user, calls } = await setup({ execute: execution.response });
    await user.click(button("Delete selection"));
    await user.click(await screen.findByRole("button", { name: sign }));
    await waitFor(() => {
      expect(calls).toContain("/api/actions/plan-1/execute");
    });
    if (destination === "slice") {
      await user.click(button("Saved slices"));
      await user.selectOptions(
        screen.getByRole("combobox", { name: "Saved slice" }),
        "Review",
      );
      await user.click(button("Load slice"));
    } else await user.click(button("Clear selection"));
    await user.click(checkbox(second));
    if (destination === "another plan") {
      await user.click(button("Delete selection"));
      expect(await screen.findByText("plan-2")).toBeVisible();
    }
    await execution.finish(actionRun);
    expect(
      await screen.findByRole("region", { name: "Receipt" }),
    ).toHaveTextContent(actionRun.id);
    expect(checkbox(second)).toBeChecked();
    expect(screen.queryByText(/earlier selection/)).not.toBeInTheDocument();
    if (destination === "another plan") {
      expect(screen.getByText("plan-2")).toBeVisible();
      expect(button(sign)).toBeEnabled();
    } else {
      expect(screen.queryByRole("button", { name: sign })).toBeNull();
      await user.click(button("Delete selection"));
      expect(await screen.findByText("plan-2")).toBeVisible();
      expect(screen.getByRole("region", { name: "Receipt" })).toHaveTextContent(
        actionRun.id,
      );
    }
    expect(calls.filter((path) => !path.endsWith("/prepare"))).toEqual([
      "/api/approvals/plan-1",
      "/api/actions/plan-1/execute",
    ]);
  },
);

it("shows the latest receipt and keeps older actions available on demand", async () => {
  const { user } = await setup();
  await user.click(button("Quarantine selection"));
  expect(await screen.findByText("receipt-1")).toBeVisible();
  await user.click(checkbox(second));
  await user.click(button("Quarantine selection"));
  expect(await screen.findByText("receipt-2")).toBeVisible();
  expect(screen.getByText("receipt-1")).not.toBeVisible();
  await user.click(screen.getByText("Earlier receipts (1)"));
  expect(screen.getByText("receipt-1")).toBeVisible();
});
