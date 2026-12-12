import { useState } from "react";

import { Button, Input } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

import type { AskRequest } from "../../api/ask";
import type { ReactNode } from "react";

const examples = [
  ["askExampleRetail", "askQuestionRetail"],
  ["askExampleAmbiguous", "askQuestionAmbiguous"],
  ["askExampleUnavailable", "askQuestionUnavailable"],
  ["askExampleOwner", "askQuestionOwner"],
  ["askExampleUpstream", "askQuestionUpstream"],
  ["askExampleDownstream", "askQuestionDownstream"],
] as const;

export function AskComposer({
  busy,
  answered = false,
  conversations,
  disabled = false,
  onSubmit,
  initialQuestion = "",
  initialMetricId,
  onActorChange,
  initialActor = "local-user",
}: {
  busy: boolean;
  answered?: boolean;
  conversations?: ReactNode;
  disabled?: boolean;
  initialQuestion?: string;
  initialMetricId?: string;
  onActorChange?: (actor: string) => void;
  initialActor?: string;
  onSubmit: (request: AskRequest) => void;
}) {
  const { t } = useI18n();
  const waiting = busy || disabled;
  const [actor, setActor] = useState(initialActor);
  const [question, setQuestion] = useState(initialQuestion);
  const [metricId, setMetricId] = useState(initialMetricId);
  const isComposing = useCompositionGuard();
  const [reference, setReference] = useState("2026-10-01");
  return (
    <form
      className="card ui-surface ask-composer"
      onSubmit={(event) => {
        event.preventDefault();
        if (
          isComposing() ||
          waiting ||
          !question.trim() ||
          !reference ||
          !actor.trim()
        )
          return;
        onSubmit({
          actor: actor.trim(),
          ...(metricId ? { metric_id: metricId } : {}),
          question: question.trim().normalize("NFC"),
          reference_instant: `${reference}T00:00:00Z`,
        });
      }}
    >
      {metricId && (
        <p className="ask-pinned">
          {t("askPinned")}: <code>{metricId}</code>
          <button
            type="button"
            onClick={() => {
              setMetricId(undefined);
            }}
          >
            {t("askUnpin")}
          </button>
        </p>
      )}
      <label htmlFor="ask-question">{t("askQuestion")}</label>
      <div className="ask-prompt">
        <textarea
          onKeyDown={(event) => {
            if (event.key === "Enter" && isComposing(event.nativeEvent))
              event.preventDefault();
          }}
          id="ask-question"
          value={question}
          rows={2}
          maxLength={2000}
          required
          disabled={waiting}
          placeholder={t("askPlaceholder")}
          onChange={(event) => {
            setQuestion(event.target.value);
          }}
        />
        <Button
          onKeyDown={(event) => {
            if (event.key === "Enter" && isComposing(event.nativeEvent))
              event.preventDefault();
          }}
          type="submit"
          variant="primary"
          disabled={waiting || !question.trim() || !reference || !actor.trim()}
        >
          {t(busy ? "askWorking" : "askSubmit")}
        </Button>
      </div>
      <details className="ask-suggestions" open={!answered}>
        <summary>{t("askExamples")}</summary>
        <div
          className="ask-examples"
          role="group"
          aria-label={t("askExamples")}
        >
          {examples.map(([label, value]) => (
            <button
              key={label}
              className="ask-example"
              type="button"
              disabled={waiting}
              onClick={() => {
                setQuestion(t(value));
                setMetricId(undefined);
                document.getElementById("ask-question")?.focus();
              }}
            >
              {t(label)}
            </button>
          ))}
        </div>
      </details>
      <div className="ask-settings">
        <div>
          <label htmlFor="ask-actor">{t("assetActor")}</label>
          <Input
            className="ask-actor"
            id="ask-actor"
            aria-describedby="ask-actor-hint"
            value={actor}
            required
            disabled={waiting}
            onChange={(event) => {
              setActor(event.target.value);
              onActorChange?.(event.target.value.trim());
            }}
          />
        </div>
        <div className="ask-reference">
          <label htmlFor="ask-reference">{t("askReference")}</label>
          <Input
            onKeyDown={(event) => {
              if (event.key === "Enter" && isComposing(event.nativeEvent))
                event.preventDefault();
            }}
            id="ask-reference"
            type="date"
            value={reference}
            min="0001-01-01"
            max="9999-12-31"
            required
            disabled={waiting}
            aria-describedby="ask-reference-hint"
            onChange={(event) => {
              setReference(event.target.value);
            }}
          />
        </div>
        {conversations}
      </div>
      <details className="ask-hints">
        <summary>{t("askSettingsHelp")}</summary>
        <p id="ask-actor-hint">{t("assetActorHelp")}</p>
        <p id="ask-reference-hint">{t("askReferenceHint")}</p>
      </details>
    </form>
  );
}
