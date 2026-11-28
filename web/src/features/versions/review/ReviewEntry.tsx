import { useState } from "react";

import { ResourceState } from "../../../components/ResourceState";
import { useI18n } from "../../../i18n/useI18n";
import { useResource } from "../../../lib/useResource";

import type { Pair } from "./diff";
import type { ActionPlan } from "../../../api/types";

interface EntryProps {
  datasetId: string;
  pair: Pair;
  onCandidate: (pair: Pair) => void;
}

function PlanLinks({
  datasetId,
  pair,
  onCandidate,
  openedAt,
}: EntryProps & { openedAt: number }) {
  const { t } = useI18n();
  const plans = useResource<ActionPlan[]>("/api/approvals");
  const matches = plans.value?.filter((plan) => {
    const params = plan.canonical_params;
    const review = params.delivery_review;
    return (
      plan.action_type === "publish_release" &&
      plan.status === "PREPARED" &&
      !!plan.plan_digest &&
      Date.parse(plan.expires_at) > openedAt &&
      params.dataset_id === datasetId &&
      params.version_id === pair.after &&
      review !== null &&
      typeof review === "object" &&
      "baseline_version_id" in review &&
      review.baseline_version_id === pair.before
    );
  });
  return (
    <>
      <ResourceState {...plans} onRetry={plans.reload} />
      {matches?.length === 0 && (
        <button
          type="button"
          className="text-button"
          data-open-candidate
          onClick={() => {
            onCandidate(pair);
          }}
        >
          {t("vrOpenCandidate", { version: pair.after })}
        </button>
      )}
      {matches?.map((plan) => (
        <a
          className="text-button"
          key={plan.id}
          href={`#/approvals?${new URLSearchParams({ plan: plan.id }).toString()}`}
        >
          {t("vrOpenPlan", { id: plan.id })}
        </a>
      ))}
    </>
  );
}

export function ReviewEntry(props: EntryProps) {
  const { t } = useI18n();
  const [openedAt, setOpenedAt] = useState<number | null>(null);
  return (
    <div className="version-review-entry">
      <button
        type="button"
        data-review-entry
        className="button subtle"
        aria-expanded={openedAt !== null}
        onClick={() => {
          setOpenedAt(openedAt === null ? Date.now() : null);
        }}
      >
        {t("vrHandoff")}
      </button>
      {openedAt !== null && <PlanLinks {...props} openedAt={openedAt} />}
    </div>
  );
}
