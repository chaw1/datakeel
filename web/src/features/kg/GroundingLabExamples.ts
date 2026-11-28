const sourceId = "field-notes";
const quote = "Reed does not use Cedar.";
const selector = {
  source_id: sourceId,
  raw_bytes_sha256:
    "9accb1c26b3e63e101bc88d0d571381ed102eb849c377d657501e1e5b5bab7a7",
  nfc_text_sha256:
    "505d37fe147e36ca488dc971aac55cd0c252b3c61d42a1d98bb03aa90e325e37",
  start: 13,
  end: 37,
};

const graph = {
  candidates: [
    { id: "cedar", name: "Cedar", type: "Organization" },
    { id: "cedar-lake", name: "Cedar Lake", type: "Project" },
    { id: "reed", name: "Reed", type: "Product" },
  ],
  edges: [
    {
      id: "e1",
      head: "cedar",
      tail: "cedar-lake",
      predicate: "kg.owns",
      status: "accepted",
    },
    {
      id: "e2",
      head: "cedar",
      tail: "reed",
      predicate: "kg.uses",
      status: "accepted",
    },
  ],
  max_candidates: 6,
  max_neighbors: 3,
};

const pages = [1, 2].map((page_no) => ({ page_no, width: 600, height: 800 }));
const headingBox = { left: 48, top: 48, right: 550, bottom: 82 };
const bodyBox = { left: 48, top: 110, right: 550, bottom: 220 };
const document = {
  schema_version: "1",
  adapter_version: "layout-v1",
  source_id: "field-report",
  pages,
  blocks: [
    {
      block_id: "title",
      kind: "heading",
      level: 1,
      text: "Field report",
      page_no: 1,
      bbox: headingBox,
    },
    {
      block_id: "summary",
      kind: "paragraph",
      text: "Counts from two field stations.",
      page_no: 1,
      bbox: bodyBox,
    },
    {
      block_id: "section",
      kind: "heading",
      level: 2,
      text: "Station totals",
      page_no: 2,
      bbox: headingBox,
    },
    {
      block_id: "counts",
      kind: "table",
      page_no: 2,
      bbox: bodyBox,
      rows: [
        ["Station", "Count"],
        ["Cedar", "23"],
        ["Reed", "31"],
        ["Maple", "17"],
        ["Aspen", "14"],
      ],
    },
  ],
};

export const examples = {
  span: {
    source: "📓 Cafe\u0301 notes\nReed does not use Cedar.\nReviewed.",
    options: JSON.stringify(
      {
        source_id: sourceId,
        selector,
        relation: {
          head: "Cedar",
          relation: "uses",
          tail: "Reed",
          evidence: quote,
        },
      },
      null,
      2,
    ),
  },
  search: { source: "cedar", options: JSON.stringify(graph, null, 2) },
  chunk: {
    source: JSON.stringify(document, null, 2),
    options: JSON.stringify(
      { max_chars: 32, max_tokens: 128, span: { start: 65, end: 73 } },
      null,
      2,
    ),
  },
};
