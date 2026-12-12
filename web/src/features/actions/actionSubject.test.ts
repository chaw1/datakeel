import { expect, it } from "vitest";

import { actionRun } from "../../test/actionFixtures";
import { dashboard } from "../../test/dashboardFixtures";

import { actionSubject } from "./actionSubject";

it("distinguishes adjacent mappings while keeping dataset names readable", () => {
  const column = (name: string) => ({
    asset_id: "source/main/orders/" + name,
    asset_type: "column",
    namespace: "default",
  });
  expect(actionSubject(actionRun, dashboard.datasets)).toBe(
    dashboard.datasets[0].name,
  );
  if (!actionRun.receipt) throw new Error("Expected a receipt fixture");
  const run = {
    ...actionRun,
    action_type: "confirm_standard_mapping" as const,
    receipt: { ...actionRun.receipt, inputs: [column("subtotal")] },
  };
  expect(actionSubject(run, [])).toBe("orders.subtotal");
  run.receipt.inputs = [column("total")];
  expect(actionSubject(run, [])).toBe("orders.total");
  run.receipt.inputs.push(column("other"));
  expect(actionSubject(run, [])).toBe(run.id);
  expect(actionSubject({ ...actionRun, receipt: null }, [])).toBe(actionRun.id);
});
