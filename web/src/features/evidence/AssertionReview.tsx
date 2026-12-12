import { useState } from "react";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { shortId } from "../../lib/format";

import { AssertionChip } from "./AssertionChip";
import { assertionConcept } from "./assertions";

import type { Assertion } from "../../api/types";

function ProducerEvent({ id }: { id: string }) {
  const { t } = useI18n();
  const [message, setMessage] = useState<"objCopied" | "evCopyFailure">();
  async function copy() {
    try {
      await navigator.clipboard.writeText(id);
      setMessage("objCopied");
    } catch {
      setMessage("evCopyFailure");
    }
  }
  return (
    <div className="assertion-origin">
      <span>
        {t("evProducer")} <code title={id}>{shortId(id)}</code>
      </span>
      <Button
        variant="link"
        title={id}
        onClick={() => {
          void copy();
        }}
      >
        {t("evCopyEvent")}
      </Button>
      <span role="status">{message && t(message)}</span>
    </div>
  );
}

export function AssertionReview({
  assertions,
  activeId,
  busy,
  onLocate,
  onDecide,
  activeConcept,
  onHover,
  numbers,
}: {
  assertions: Assertion[];
  activeId: string;
  busy: boolean;
  onLocate: (id: string) => void;
  onDecide: (assertion: Assertion, status: Assertion["status"]) => void;
  activeConcept: string;
  onHover: (id: string) => void;
  numbers: string[];
}) {
  const { t } = useI18n();
  return (
    <section className="assertion-review" aria-label={t("evReview")}>
      <h3>{t("evReview")}</h3>
      {!assertions.length && <p className="muted">{t("evNoAssertions")}</p>}
      {assertions.map((assertion) => (
        <article
          className={`assertion-review-card ${assertion.status}${activeId === assertion.id ? " is-active" : ""}${activeConcept === assertionConcept(assertion) ? " is-linked" : ""}`}
          data-assertion-id={assertion.id}
          aria-current={activeId === assertion.id ? "true" : undefined}
          data-anchor-id={assertionConcept(assertion) ?? undefined}
          onMouseEnter={() => {
            onHover(assertionConcept(assertion) ?? "");
          }}
          onMouseLeave={() => {
            onHover("");
          }}
          onFocusCapture={() => {
            onHover(assertionConcept(assertion) ?? "");
          }}
          onBlurCapture={() => {
            onHover("");
          }}
          key={assertion.id}
          aria-label={`${assertion.predicate}: ${assertion.id || assertion.producer_event_id}`}
        >
          <div className="section-heading">
            <div>
              <sup>
                {numbers.indexOf(assertionConcept(assertion) ?? "") >= 0
                  ? numbers.indexOf(assertionConcept(assertion) ?? "") + 1
                  : ""}
              </sup>
              <AssertionChip assertion={assertion} showSource={false} />
            </div>
            <span className="badge gray">{t(assertion.status)}</span>
          </div>
          <div className="assertion-review-controls">
            <Button
              variant="link"
              aria-pressed={activeId === assertion.id}
              onClick={() => {
                onLocate(assertion.id || "");
              }}
            >
              {t("evLocate")}
            </Button>
            {(
              [
                ["accepted", "evAccept"],
                ["rejected", "evReject"],
                ["candidate", "evRestore"],
              ] as const
            ).map(([status, label]) => (
              <Button
                size="sm"
                variant={
                  status === "candidate"
                    ? "ghost"
                    : status === "rejected"
                      ? "danger"
                      : activeId === assertion.id
                        ? "primary"
                        : "secondary"
                }
                key={status}
                disabled={busy || !assertion.id || assertion.status === status}
                onClick={() => {
                  onDecide(assertion, status);
                }}
              >
                {t(label)}
              </Button>
            ))}
          </div>
          <ProducerEvent id={assertion.producer_event_id} />
          <details>
            <summary>{t("evFullAssertion")}</summary>
            <pre>{JSON.stringify(assertion, null, 2)}</pre>
          </details>
        </article>
      ))}
    </section>
  );
}
