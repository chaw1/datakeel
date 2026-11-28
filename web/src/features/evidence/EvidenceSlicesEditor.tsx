import { useId, useLayoutEffect, useRef, useState } from "react";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

import type { KeyboardEvent } from "react";

export type SliceEditor = {
  mode: "save" | "rename" | "import" | "export" | "delete" | "reset";
  name: string;
  initial: string;
  original: string;
};

const titles = {
  save: "evSlicesSaveCurrent",
  rename: "evSlicesRename",
  import: "evSlicesImport",
  export: "evSlicesExport",
  delete: "evSlicesDelete",
  reset: "evSlicesConfirmReset",
} as const;
const submitLabels = {
  save: "evSlicesSave",
  rename: "evSlicesSaveName",
  import: "evSlicesAdd",
  delete: "evSlicesConfirmDelete",
  reset: "evSlicesConfirmReset",
} as const;

export function EvidenceSlicesEditor({
  editor,
  busy,
  errorId,
  onCancel,
  onSubmit,
}: {
  editor: SliceEditor;
  busy: boolean;
  errorId?: string;
  onCancel: () => void;
  onSubmit: (text: string) => void;
}) {
  const { t } = useI18n();
  const composing = useCompositionGuard();
  const { mode } = editor;
  const [text, setText] = useState(editor.initial);
  const hintId = useId();
  const form = useRef<HTMLFormElement>(null);
  const nameMode = mode === "save" || mode === "rename";
  const jsonMode = mode === "export" || mode === "import";
  useLayoutEffect(() => {
    const field = form.current?.querySelector("input, textarea");
    if (
      field instanceof HTMLInputElement ||
      field instanceof HTMLTextAreaElement
    ) {
      field.focus();
      if (mode === "rename" || mode === "export") field.select();
    } else {
      form.current
        ?.querySelector<HTMLButtonElement>('button[type="button"]')
        ?.focus();
    }
  }, [mode]);
  function cancelWithEscape(event: KeyboardEvent) {
    if (!busy && event.key === "Escape" && !composing(event.nativeEvent)) {
      event.preventDefault();
      event.stopPropagation();
      onCancel();
    }
  }
  return (
    <form
      className="evidence-slice-editor"
      aria-label={t(titles[mode])}
      ref={form}
      onSubmit={(event) => {
        event.preventDefault();
        if (!composing() && !busy && mode !== "export") onSubmit(text);
      }}
    >
      {nameMode && (
        <label>
          {t("evSlicesName")}
          <input
            onKeyDown={cancelWithEscape}
            className="ui-input"
            value={text}
            aria-describedby={errorId}
            aria-invalid={errorId ? true : undefined}
            onChange={(event) => {
              setText(event.target.value);
            }}
          />
        </label>
      )}
      {jsonMode && (
        <>
          <label>
            {t("evSlicesJson")}
            <textarea
              onKeyDown={cancelWithEscape}
              rows={5}
              readOnly={mode === "export"}
              spellCheck={false}
              aria-describedby={[hintId, errorId].filter(Boolean).join(" ")}
              aria-invalid={errorId ? true : undefined}
              value={text}
              onChange={(event) => {
                setText(event.target.value);
              }}
            />
          </label>
          <p id={hintId}>
            {t(mode === "import" ? "evSlicesPaste" : "evSlicesCopy")}
          </p>
        </>
      )}
      {mode === "delete" && (
        <p>
          {t("evSlicesDeletePrompt")} <bdi>{editor.name}</bdi>
        </p>
      )}
      {mode === "reset" && <p>{t("evSlicesResetPrompt")}</p>}
      <div className="evidence-slice-actions">
        {mode !== "export" && (
          <Button
            onKeyDown={cancelWithEscape}
            type="submit"
            size="sm"
            disabled={busy}
            variant={
              mode === "delete" || mode === "reset" ? "danger" : "primary"
            }
          >
            {t(submitLabels[mode])}
          </Button>
        )}
        <Button
          onKeyDown={cancelWithEscape}
          size="sm"
          onClick={onCancel}
          disabled={busy}
        >
          {t(mode === "export" ? "evSlicesDone" : "evSlicesCancel")}
        </Button>
      </div>
    </form>
  );
}
