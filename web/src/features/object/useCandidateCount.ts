import { useEffect, useState } from "react";

import { datasetCandidates } from "../../api/objectSamples";

import type { ObjectData } from "../../api/objects";

// A new data snapshot also invalidates the count after a review or version change.
export function useCandidateCount(data: ObjectData) {
  const [result, setResult] = useState<{
    source: ObjectData;
    value: string | number;
  }>();
  useEffect(() => {
    if (!data.deferredCandidates) return;
    const controller = new AbortController();
    function finish(value: string | number) {
      if (!controller.signal.aborted) setResult({ source: data, value });
    }
    void datasetCandidates(
      data.target.id,
      data.target.versionId,
      controller.signal,
    ).then(finish, () => {
      finish("—");
    });
    return () => {
      controller.abort();
    };
  }, [data]);
  if (!data.deferredCandidates) return undefined;
  return result?.source === data ? result.value : "…";
}
