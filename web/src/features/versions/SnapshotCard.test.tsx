import { createHash, webcrypto } from "node:crypto";

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { dataset, version } from "../../test/fixtures";

import { SnapshotCard } from "./SnapshotCard";

it("inspects the selected snapshot's exact JSON digest and withholds it for an incomplete manifest", async () => {
  vi.stubGlobal("crypto", webcrypto);
  const user = userEvent.setup();
  const partial = { ...version, file_count: 2 };
  const items = [version];
  const props = { datasetId: dataset.id, items, onSelect: vi.fn() };
  const { rerender } = render(
    <SnapshotCard {...props} selectedId={version.id} />,
  );
  const expected = createHash("sha256")
    .update(JSON.stringify(version.manifest))
    .digest("hex");
  expect(screen.queryByText(expected)).not.toBeInTheDocument();
  await user.click(screen.getByText("Local snapshot JSON · SHA-256"));
  expect(await screen.findByText(expected)).toBeVisible();
  rerender(
    <SnapshotCard {...props} items={[partial]} selectedId={partial.id} />,
  );
  expect(screen.queryByText(expected)).not.toBeInTheDocument();
  expect(
    screen.getByText(
      "The complete manifest is required to calculate this fingerprint.",
    ),
  ).toBeVisible();
});
