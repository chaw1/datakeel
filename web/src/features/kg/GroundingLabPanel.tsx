import { useRef, useState } from "react";

import { ApiError } from "../../api/client";
import { Button, Input, SegmentedTabs, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { examples } from "./GroundingLabExamples";
import { GroundingLabResults } from "./GroundingLabResults";
import { pinSelection } from "./GroundingLabSelection";
import { runGrounding } from "./knowledgeLabApi";
import "./grounding-lab.css";

import type {
  GroundingDraft,
  GroundingMode,
  GroundingResult,
} from "./knowledgeLabApi";

const labels = {
  span: {
    title: "groundLabSpan",
    help: "groundLabSpanHelp",
    source: "groundLabSource",
    options: "groundLabClaim",
    run: "groundLabVerify",
  },
  search: {
    title: "groundLabSearch",
    help: "groundLabSearchHelp",
    source: "groundLabQuery",
    options: "groundLabGraph",
    run: "groundLabRank",
  },
  chunk: {
    title: "groundLabChunk",
    help: "groundLabChunkHelp",
    source: "groundLabDocument",
    options: "groundLabBudget",
    run: "groundLabPreview",
  },
} as const;
const modes = ["span", "search", "chunk"] as const;

function LabEditor({ mode }: { mode: GroundingMode }) {
  const { t } = useI18n();
  const [draft, setDraft] = useState<GroundingDraft>(examples[mode]);
  const [result, setResult] = useState<GroundingResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const copy = labels[mode];
  const sourceField = useRef<HTMLTextAreaElement>(null);

  async function pin() {
    const field = sourceField.current;
    if (!field) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const options = await pinSelection(
        draft,
        field.selectionStart,
        field.selectionEnd,
      );
      setDraft({ ...draft, options });
    } catch (cause) {
      if (cause instanceof RangeError) setError(t("groundLabBadSelection"));
      else if (cause instanceof SyntaxError) setError(t("groundLabJSON"));
      else setError(t("groundLabInvalid"));
    } finally {
      setBusy(false);
    }
  }

  function edit(next: Partial<GroundingDraft>) {
    setDraft({ ...draft, ...next });
    setResult(null);
    setError("");
  }
  async function run(input: GroundingDraft) {
    setDraft(input);
    setResult(null);
    setError("");
    setBusy(true);
    try {
      setResult(await runGrounding(mode, input));
    } catch (cause) {
      if (cause instanceof SyntaxError) setError(t("groundLabJSON"));
      else if (cause instanceof ApiError && cause.status === 422)
        setError(`${t("groundLabInvalid")} ${cause.message}`);
      else setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p className="grounding-help">{t(copy.help)}</p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void run(draft);
        }}
      >
        <fieldset
          className="grounding-fields"
          aria-label={t(copy.title)}
          disabled={busy}
        >
          <label>
            {t(copy.source)}
            {mode === "search" ? (
              <Input
                required
                maxLength={512}
                value={draft.source}
                onChange={(event) => {
                  edit({ source: event.target.value });
                }}
              />
            ) : (
              <textarea
                ref={sourceField}
                aria-describedby={
                  mode === "span" ? "grounding-pin-hint" : undefined
                }
                required
                rows={mode === "span" ? 4 : 10}
                spellCheck={false}
                value={draft.source}
                onChange={(event) => {
                  edit({ source: event.target.value });
                }}
              />
            )}
          </label>
          <label>
            {t(copy.options)}
            <textarea
              required
              rows={7}
              spellCheck={false}
              value={draft.options}
              onChange={(event) => {
                edit({ options: event.target.value });
              }}
            />
          </label>
          {mode === "span" && (
            <small id="grounding-pin-hint" className="grounding-pin-hint">
              {t("groundLabPinHint")}
            </small>
          )}
          <div className="grounding-actions">
            <Button type="submit" variant="primary">
              {busy ? t("groundLabBusy") : t(copy.run)}
            </Button>
            {mode === "span" && (
              <Button
                onClick={() => {
                  void pin();
                }}
              >
                {t("groundLabPin")}
              </Button>
            )}
            <Button
              onClick={() => {
                void run(examples[mode]);
              }}
            >
              {t("groundLabExample")}
            </Button>
          </div>
        </fieldset>
      </form>
      {error && (
        <p className="grounding-error" role="alert">
          {error}
        </p>
      )}
      <div aria-live="polite" aria-busy={busy}>
        {result && <GroundingLabResults result={result} />}
      </div>
    </>
  );
}

export function GroundingLabPanel() {
  const { t } = useI18n();
  const [mode, setMode] = useState<GroundingMode>("span");
  return (
    <Surface
      as="section"
      className="grounding-lab"
      aria-label={t("groundLabTitle")}
    >
      <h2>{t("groundLabTitle")}</h2>
      <SegmentedTabs
        label={t("groundLabTitle")}
        items={modes.map((id) => ({ id, label: t(labels[id].title) }))}
        activeId={mode}
        onSelect={setMode}
      />
      {modes.map((id) => (
        <div key={id} hidden={mode !== id}>
          <LabEditor mode={id} />
        </div>
      ))}
    </Surface>
  );
}
