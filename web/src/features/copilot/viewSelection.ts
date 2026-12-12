import { createContext, useContext, useLayoutEffect, useMemo } from "react";

import type { Dataset, EvidenceSample } from "../../api/types";

export type ViewSelection = {
  page: "kg" | "evidence";
  datasetId: string;
  versionId?: string;
  fileIds?: string[];
};

export const SelectionContext = createContext<
  ((value: ViewSelection | null) => void) | null
>(null);

export function useViewSelection(selection: ViewSelection | null) {
  const publish = useContext(SelectionContext);
  useLayoutEffect(() => {
    if (!publish) return;
    publish(selection);
    return () => {
      publish(null);
    };
  }, [publish, selection]);
}

export function useGraphSelection(
  datasetId: string,
  versionId: string | undefined,
  ready: boolean,
) {
  const selection = useMemo<ViewSelection | null>(
    () => (ready ? { page: "kg", datasetId, versionId } : null),
    [datasetId, versionId, ready],
  );
  useViewSelection(selection);
}

export function useEvidenceSelection(
  datasetId: string,
  rows: EvidenceSample[] | undefined,
  selected: EvidenceSample[],
  detail: EvidenceSample | null,
) {
  const scope = useMemo<ViewSelection | null>(() => {
    if (!rows) return null;
    const files = detail ? [detail] : selected;
    const samples = files.length ? files : rows;
    if (samples.some((item) => item.dataset_id !== datasetId)) return null;
    const versions = new Set(samples.map((item) => item.source_version));
    if (
      files.length &&
      (versions.size !== 1 || files.some((item) => item.deleted))
    )
      return null;
    return {
      page: "evidence",
      datasetId,
      versionId: versions.size === 1 ? samples[0]?.source_version : undefined,
      fileIds: files.map((item) => item.asset_ref.asset_id),
    };
  }, [datasetId, rows, selected, detail]);
  useViewSelection(scope);
}

export function activeDatasetId(
  datasets: Dataset[],
  chosen: string,
  preferred: string | undefined,
  fallback: string,
) {
  return (
    [chosen, preferred, fallback].find(
      (id) => id && datasets.some((item) => item.id === id),
    ) ??
    datasets.at(0)?.id ??
    ""
  );
}
