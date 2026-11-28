import { ApiError, requireSuccess } from "../../api/client";

import type { PredictionRankingReport } from "./labelSchemas";
import type { MetricVerificationResult } from "./metricSchemas";
import type { ReviewBatchesResult } from "./reviewSchemas";

export type AuditResult =
  | { id: "label-ranking"; data: PredictionRankingReport }
  | { id: "review-batches"; data: ReviewBatchesResult }
  | { id: "metric-verify"; data: MetricVerificationResult };
export type AuditId = AuditResult["id"];

function validationMessages(body: unknown): string {
  if (
    !body ||
    typeof body !== "object" ||
    !("detail" in body) ||
    !Array.isArray(body.detail)
  )
    return "";
  return (body.detail as unknown[])
    .slice(0, 3)
    .flatMap((issue) => {
      if (
        !issue ||
        typeof issue !== "object" ||
        !("msg" in issue) ||
        typeof issue.msg !== "string"
      )
        return [];
      const location =
        "loc" in issue && Array.isArray(issue.loc)
          ? (issue.loc as unknown[])
              .filter(
                (value) =>
                  typeof value === "number" || typeof value === "string",
              )
              .join(".")
          : "";
      return [`${location} ${issue.msg}`.trim()];
    })
    .join(" · ");
}

export async function previewAudit(
  id: AuditId,
  input: string,
): Promise<AuditResult> {
  const response = await fetch(`/api/audits/${id}/preview`, {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    // Keep numeric literals intact for the verifier's typed fixture and replay digest.
    body: input,
  });
  if (response.status === 422) {
    const body: unknown = await response
      .clone()
      .json()
      .catch(() => null);
    const messages = validationMessages(body);
    if (messages) throw new ApiError(422, `422 ${messages}`);
  }
  await requireSuccess(response);
  const data: unknown = await response.json();
  switch (id) {
    case "label-ranking":
      return { id, data: data as PredictionRankingReport };
    case "review-batches":
      return { id, data: data as ReviewBatchesResult };
    case "metric-verify":
      return { id, data: data as MetricVerificationResult };
  }
}
