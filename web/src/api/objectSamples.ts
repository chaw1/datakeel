import { queryEvidence } from "./evidence";

import type { EvidenceSample } from "./types";

async function* pages(
  datasetId: string,
  versionId?: string,
  includeDeleted = false,
  signal?: AbortSignal,
) {
  let cursor: string | null = null;
  do {
    const page = await queryEvidence(
      {
        schema_version: "1.1",
        namespace: "default",
        object_type: "file",
        include_deleted: includeDeleted,
        limit: 10000,
        page_size: 200,
        sort: "review",
        dataset_id: datasetId,
        version_ids: versionId ? [versionId] : [],
        cursor,
      },
      signal,
    );
    yield page;
    cursor = page.next_cursor;
  } while (cursor);
}

export async function samples(
  datasetId: string,
  versionId?: string,
  includeDeleted = false,
) {
  const items: EvidenceSample[] = [];
  for await (const page of pages(datasetId, versionId, includeDeleted)) {
    items.push(...page.items);
  }
  return items;
}

export function candidateCount(items: EvidenceSample[]) {
  return items.reduce(
    (sum, sample) =>
      sum +
      sample.assertions.filter((item) => item.status === "candidate").length,
    0,
  );
}

export async function datasetCandidates(
  datasetId: string,
  versionId: string | undefined,
  signal: AbortSignal,
) {
  let count = 0;
  let truncated = false;
  for await (const page of pages(datasetId, versionId, false, signal)) {
    signal.throwIfAborted();
    count += candidateCount(page.items);
    truncated ||= page.truncated;
  }
  return truncated ? `≥${String(count)}` : count;
}
