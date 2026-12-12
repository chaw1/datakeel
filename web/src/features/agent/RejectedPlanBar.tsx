import { useRef, useState } from "react";

import { decidePlan } from "../../api/actions";
import { Button, Input } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { latestPausedPlan } from "./pausedPlan";

import type { ActionPlan, Conversation } from "../../api/types";

export function RejectedPlanBar({
  conversation,
  plan: suppliedPlan,
  busy,
  onReplan,
}: {
  conversation?: Conversation;
  plan?: ActionPlan;
  busy: boolean;
  onReplan: (planId: string, guidance: string) => Promise<void>;
}) {
  const { t } = useI18n();
  const [reason, setReason] = useState("");
  const [guidance, setGuidance] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const locked = useRef(false);
  const plan = suppliedPlan ?? (conversation && latestPausedPlan(conversation));
  if (
    !plan ||
    conversation?.config.dry_run ||
    (conversation && plan.status !== "REJECTED")
  )
    return null;
  const rejected = plan.status === "REJECTED";
  async function replan() {
    if (!plan || locked.current || busy || (!rejected && !reason.trim()))
      return;
    locked.current = true;
    setPending(true);
    setError("");
    try {
      if (!rejected) await decidePlan(plan, false, reason.trim());
      await onReplan(plan.id, guidance.trim());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      locked.current = false;
      setPending(false);
    }
  }
  return (
    <section
      className="agent-stop rejected-plan-bar"
      aria-label={t("rejectedPlanTitle")}
    >
      {rejected ? (
        <p>
          {conversation?.rejection_reasons?.[plan.id] || t("rejectionNoReason")}
        </p>
      ) : (
        <label>
          {t("rejectionReason")}
          <Input
            value={reason}
            maxLength={2000}
            disabled={busy || pending}
            onChange={(e) => {
              setReason(e.target.value);
            }}
          />
        </label>
      )}
      <label>
        {t("replanGuidance")}
        <Input
          value={guidance}
          maxLength={2000}
          disabled={busy || pending}
          onChange={(e) => {
            setGuidance(e.target.value);
          }}
        />
      </label>
      <Button
        size="sm"
        disabled={busy || pending || (!rejected && !reason.trim())}
        onClick={() => {
          void replan();
        }}
      >
        {t(rejected ? "replanRejected" : "rejectAndReplan")}
      </Button>
      {error && (
        <p role="alert" className="error-text">
          {error}
        </p>
      )}
    </section>
  );
}
