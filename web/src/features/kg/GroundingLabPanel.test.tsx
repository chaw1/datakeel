import { createHash, webcrypto } from "node:crypto";

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { examples } from "./GroundingLabExamples";
import { GroundingLabPanel } from "./GroundingLabPanel";

function reply(data: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(data), { status }));
}
const button = (name: string) => screen.getByRole("button", { name });

it("sends both frozen revisions and highlights the server slice with independent review hints", async () => {
  const { source_id, selector, relation } = JSON.parse(
    examples.span.options,
  ) as {
    source_id: string;
    selector: { start: number; end: number };
    relation: { evidence: string };
  };
  const fetch = vi
    .fn()
    .mockImplementationOnce(() =>
      reply({
        selector,
        quote: relation.evidence,
        support: "verbatim",
        review_hints: ["local_negation", "roles_reversed"],
      }),
    )
    .mockImplementationOnce(() =>
      reply({ detail: "Source identity or byte revision mismatch" }, 422),
    );
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<GroundingLabPanel />);
  await user.click(button("Run example"));
  const mark = await screen.findByText("Reed does not use Cedar.", {
    selector: "mark",
  });
  expect(mark.parentElement?.textContent).toBe(
    examples.span.source.normalize("NFC"),
  );
  expect(screen.getByText("Exact quote")).toBeVisible();
  expect(screen.getByText("Local negation detected")).toBeVisible();
  expect(screen.getByText("Head and tail appear reversed")).toBeVisible();
  expect(fetch).toHaveBeenCalledWith(
    "/api/kg/grounding/verify-span",
    expect.objectContaining({
      body: JSON.stringify({
        source_id,
        selector,
        relation,
        source_text: examples.span.source,
      }),
    }),
  );
  await user.type(screen.getByLabelText("Original source text"), "!");
  expect(mark).not.toBeInTheDocument();
  await user.click(button("Verify span"));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "revision mismatch",
  );
  expect(document.querySelector("mark")).toBeNull();
});

it("pins raw and normalized hashes with NFC scalar offsets only on demand", async () => {
  vi.stubGlobal("crypto", webcrypto);
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<GroundingLabPanel />);
  const source = "🧪 Cafe\u0301 notes";
  const field = screen.getByRole<HTMLTextAreaElement>("textbox", {
    name: "Original source text",
  });
  const options = screen.getByLabelText<HTMLTextAreaElement>(
    "Source identity, selector and claim (JSON)",
  );
  fireEvent.change(field, { target: { value: source } });
  field.setSelectionRange(3, 8);
  await user.click(button("Pin source selection"));
  const digest = (s: string) => createHash("sha256").update(s).digest("hex");
  const selector = {
    source_id: "field-notes",
    raw_bytes_sha256: digest(source),
    nfc_text_sha256: digest(source.normalize("NFC")),
    start: 2,
    end: 6,
  };
  await waitFor(() => {
    expect(JSON.parse(options.value)).toMatchObject({ selector });
  });
  for (const range of [
    [3, 7],
    [1, 6],
  ]) {
    field.setSelectionRange(range[0], range[1]);
    await user.click(button("Pin source selection"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Select complete characters",
    );
    expect(JSON.parse(options.value)).toMatchObject({ selector });
  }
  field.setSelectionRange(0, 0);
  await user.click(button("Pin source selection"));
  await waitFor(() => {
    expect(JSON.parse(options.value)).toMatchObject({
      selector: { start: 0, end: 12 },
    });
  });
  expect(fetch).not.toHaveBeenCalled();
});

it("ranks the edited query, renders channel ranks and resets to the example in one click", async () => {
  const hit = {
    entity: { asset_ref: { asset_id: "reed" }, name: "Reed", type: "Product" },
    score: 1 / 61,
    lexical_rank: null,
    neighbor_rank: 1,
  };
  const fetch = vi
    .fn<typeof globalThis.fetch>()
    .mockImplementationOnce(() => reply({ hits: [] }))
    .mockImplementationOnce(() => reply({ hits: [hit] }));
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<GroundingLabPanel />);
  await user.click(button("Hybrid search (RRF)"));
  const field = screen.getByLabelText("Search text");
  await user.clear(field);
  await user.type(field, "lake");
  await user.click(button("Rank candidates"));
  expect(await screen.findByText("No matching entities.")).toBeVisible();
  expect(fetch).toHaveBeenCalledWith(
    "/api/kg/grounding/hybrid-search",
    expect.anything(),
  );
  expect(fetch.mock.calls[0][1]?.body).toContain('"text":"lake"');
  await user.click(button("Run example"));
  expect(field).toHaveValue("cedar");
  expect(
    await screen.findByRole("meter", { name: "Reed · RRF score" }),
  ).toHaveAttribute("value", String(hit.score));
  expect(screen.getByText("Lexical rank — · Neighbor rank 1")).toBeVisible();
});

it("sends layout bytes intact and shows hashes, page geometry and table breadcrumbs", async () => {
  const preview = {
    projection: {
      raw_bytes_sha256: "c".repeat(64),
      nfc_text_sha256: "d".repeat(64),
    },
    geometry: [
      {
        block_id: "counts",
        page_no: 2,
        start: 12,
        end: 39,
        bbox: { left: 3, top: 4, right: 50, bottom: 62 },
      },
    ],
    chunks: [
      {
        text: "Station\tCount\nCedar\t23",
        heading_path: ["Field report", "Station totals"],
        page_numbers: [2],
        table_integrity: "row_split",
        source_spans: [{ start: 12, end: 39 }],
      },
    ],
  };
  const fetch = vi.fn(() => reply(preview));
  vi.stubGlobal("fetch", fetch);
  const user = userEvent.setup();
  render(<GroundingLabPanel />);
  await user.click(button("Document chunks (layout-v1)"));
  await user.click(button("Run example"));
  expect(
    await screen.findByText("Field report › Station totals"),
  ).toBeVisible();
  expect(screen.getByText("d".repeat(64))).toBeVisible();
  expect(screen.getAllByText("Page 2")).toHaveLength(2);
  expect(screen.getByText("counts").parentElement).toHaveTextContent(
    "(3, 4) – (50, 62)",
  );
  expect(screen.getByText("Table rows with repeated header")).toBeVisible();
  expect(fetch).toHaveBeenCalledWith(
    "/api/datasheets/interchange/chunk-preview",
    expect.objectContaining({
      body: JSON.stringify({
        max_chars: 32,
        max_tokens: 128,
        span: { start: 65, end: 73 },
        document: examples.chunk.source,
      }),
    }),
  );
  fireEvent.change(
    screen.getByLabelText("Chunk budgets and lookup interval (JSON)"),
    { target: { value: "[1,2]" } },
  );
  await user.click(button("Preview chunks"));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Enter a JSON object",
  );
  expect(fetch).toHaveBeenCalledOnce();
});
