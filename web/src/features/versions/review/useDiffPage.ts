import { useEffect, useState } from "react";

import { requireSuccess } from "../../../api/client";

import { matchesPage, pageSize } from "./diff";

import type { Diff, Page, Pair } from "./diff";

export function useDiffPage(
  datasetId: string,
  pair: Pair,
  page: Page,
  mismatch: string,
) {
  const { category, offset } = page;
  const { before, after } = pair;
  const path = `/api/datasets/${encodeURIComponent(datasetId)}/diff?${new URLSearchParams(
    {
      before,
      after,
      category,
      offset: String(offset),
      limit: String(pageSize),
    },
  ).toString()}`;
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{
    path: string;
    revision: number;
    value?: Diff;
    error?: string;
  }>();
  useEffect(() => {
    const controller = new AbortController();
    async function read() {
      try {
        const response = await fetch(path, {
          method: "GET",
          headers: { Accept: "application/json" },
          signal: controller.signal,
        });
        await requireSuccess(response);
        const value = (await response.json()) as Diff;
        if (
          !matchesPage(
            value,
            datasetId,
            { before, after },
            { category, offset },
          )
        )
          throw new Error(mismatch);
        if (!controller.signal.aborted) setResult({ path, revision, value });
      } catch (reason) {
        if (!controller.signal.aborted)
          setResult({
            path,
            revision,
            error: reason instanceof Error ? reason.message : String(reason),
          });
      }
    }
    void read();
    return () => {
      controller.abort();
    };
  }, [path, revision, before, after, datasetId, category, offset, mismatch]);
  const current =
    result?.path === path && result.revision === revision ? result : undefined;
  return {
    value: current?.value,
    loading: !current,
    error: current?.error ?? "",
    reload: () => {
      setRevision((v) => v + 1);
    },
  };
}
