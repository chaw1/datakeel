import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { dataset, file, version } from "../../../test/fixtures";
import { VersionCompare } from "../VersionCompare";

import type { Category } from "./diff";

const versions = [
  version,
  { ...version, id: "candidate", created_at: version.created_at + 1 },
  { ...version, id: "earlier", created_at: version.created_at - 1 },
];
const summary = {
  annotation_count: 0,
  label_count: 0,
  quality_score: 80,
  quality_basis: "mean_file_quality",
};
function page(after: string, category: Category = "added", offset = 0) {
  const counts = {
    added: 51,
    removed: 1,
    content_changed: 0,
    metadata_changed: 0,
    unchanged: 1,
  };
  return {
    dataset_id: dataset.id,
    before_version: "earlier",
    after_version: after,
    counts,
    before_summary: summary,
    after_summary: summary,
    files: Array.from(
      { length: Math.min(50, counts[category] - offset) },
      (_, index) => {
        const id = `${category}-${String(index + offset)}`;
        const portable = {
          ...file,
          id,
          filename: `${after}.mp4`,
          annotation_count: 0,
          label_count: 0,
          lineage_refs: [],
        };
        return {
          file_id: id,
          category,
          before:
            category === "added"
              ? null
              : { ...portable, source_version: "earlier" },
          after:
            category === "removed"
              ? null
              : { ...portable, source_version: after },
        };
      },
    ),
    next_offset: offset + 50 < counts[category] ? offset + 50 : null,
  };
}
function respond(value: unknown) {
  return new Response(JSON.stringify(value));
}

it("ignores an aborted comparison even when the transport eventually resolves it", async () => {
  let release: ((value: Response) => void) | undefined;
  const delayed = new Promise<Response>((resolve) => {
    release = resolve;
  });
  const fetch = vi.fn((path: string, init: RequestInit) => {
    expect(init.method).toBe("GET");
    return path.includes("after=candidate")
      ? delayed
      : Promise.resolve(respond(page(version.id)));
  });
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<VersionCompare datasetId={dataset.id} versions={versions} />);
  const compare = screen.getByRole("button", { name: "Compare versions" });
  await user.click(compare);
  await user.selectOptions(screen.getByLabelText("After version"), version.id);
  expect(fetch.mock.calls[0][1].signal?.aborted).toBe(true);
  await user.click(compare);
  const current = await screen.findByRole("button", {
    name: `Review ${version.id}.mp4 (added-0)`,
  });
  await act(async () => {
    release?.(respond(page("candidate")));
    await delayed;
  });
  expect(current).toBeVisible();
  expect(
    screen.queryByRole("button", { name: /Review candidate.mp4/ }),
  ).toBeNull();
});

it("refuses diff facts copied from the other side of a frozen pair", async () => {
  const wrong = page("candidate");
  wrong.files = [
    {
      ...wrong.files[0],
      after: {
        ...file,
        filename: "unrelated.mp4",
        source_version: "earlier",
        annotation_count: 0,
        label_count: 0,
        lineage_refs: [],
      },
    },
  ];
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(respond(wrong))),
  );
  const user = userEvent.setup();
  render(<VersionCompare datasetId={dataset.id} versions={versions} />);
  await user.click(screen.getByRole("button", { name: "Compare versions" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Material does not match",
  );
  expect(screen.queryByText("unrelated.mp4")).toBeNull();
});

it("moves focus across page and category boundaries and returns to the same filtered row", async () => {
  const read = vi.fn((path: string, init: RequestInit) => {
    expect(init.method).toBe("GET");
    const q = new URL(path, "http://localhost").searchParams;
    expect(q.get("limit")).toBe("50");
    return Promise.resolve(
      respond(
        page(
          "candidate",
          q.get("category") as Category,
          Number(q.get("offset")),
        ),
      ),
    );
  });
  vi.stubGlobal("fetch", read);
  const user = userEvent.setup();
  render(<VersionCompare datasetId={dataset.id} versions={versions} />);
  await user.click(screen.getByRole("button", { name: "Compare versions" }));
  const only = screen.getByRole("checkbox", { name: "Changes only" });
  await user.click(only);
  const last = await screen.findByRole("button", {
    name: "Review candidate.mp4 (added-49)",
  });
  act(() => {
    last.focus();
  });
  await user.keyboard("j");
  await waitFor(() => {
    expect(document.activeElement).toHaveAttribute(
      "data-review-file",
      "added-50",
    );
  });
  await user.keyboard("j");
  await waitFor(() => {
    expect(document.activeElement).toHaveAttribute(
      "data-review-file",
      "removed-0",
    );
  });
  await user.keyboard("k");
  await waitFor(() => {
    expect(document.activeElement).toHaveAttribute(
      "data-review-file",
      "added-50",
    );
  });
  await user.keyboard("{Enter}");
  const back = await screen.findByRole("button", {
    name: "Return to this change",
  });
  expect(screen.getByRole("dialog")).toHaveTextContent("Added · absent before");
  await user.click(back);
  expect(document.activeElement).toHaveAttribute(
    "data-review-file",
    "added-50",
  );
  expect(only).toBeChecked();
  expect(screen.queryByRole("button", { name: /^Unchanged ·/ })).toBeNull();
});
