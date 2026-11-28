import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { createMemory } from "../../api/memory";
import { Button, Select } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import type { MemoryEntry } from "../../api/types";
import type { KeyboardEvent } from "react";

import "./memory-capture.css";

export function SaveAsMemoryModal({
  content: initialContent,
  datasetId,
  conversationId,
  onClose,
}: {
  content: string;
  datasetId?: string | null;
  conversationId?: string;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const id = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const pending = useRef(false);
  const attempt = useRef({ signature: "", key: "" });
  const [content, setContent] = useState(initialContent);
  const [scope, setScope] = useState(datasetId ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<MemoryEntry | null>(null);
  useEffect(() => {
    const previous = document.activeElement;
    const modal = dialog.current;
    if (modal?.showModal) modal.showModal();
    else modal?.setAttribute("open", "");
    input.current?.focus();
    return () => {
      if (previous instanceof HTMLElement) previous.focus();
    };
  }, []);
  useEffect(() => {
    if (saved)
      dialog.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [saved]);
  function keyboard(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key === "Escape" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (!pending.current) onClose();
    }
    if (event.key !== "Tab") return;
    const controls = dialog.current?.querySelectorAll<HTMLElement>(
      "button:not(:disabled), select:not(:disabled), textarea:not(:disabled)",
    );
    const first = controls?.[0];
    const last = controls?.[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  }
  async function save() {
    const trimmed = content.trim();
    if (pending.current || !trimmed || trimmed.length > 6000 || saved) return;
    pending.current = true;
    setBusy(true);
    setError("");
    const signature = JSON.stringify([trimmed, scope]);
    if (attempt.current.signature !== signature)
      attempt.current = { signature, key: crypto.randomUUID() };
    try {
      setSaved(
        await createMemory({
          content: trimmed,
          dataset_id: scope || null,
          source_conversation_id: conversationId ?? null,
          idempotency_key: attempt.current.key,
        }),
      );
    } catch {
      setError(t("memoryCaptureError"));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  return createPortal(
    <dialog
      ref={dialog}
      className="memory-capture-dialog"
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-hint`}
      aria-modal="true"
      onKeyDown={keyboard}
      onCancel={(event) => {
        event.preventDefault();
        if (!pending.current) onClose();
      }}
    >
      <h2 id={`${id}-title`}>{t("memoryCaptureTitle")}</h2>
      <p id={`${id}-hint`} className="muted small">
        {t("memoryCaptureHint")}
      </p>
      {saved ? (
        <>
          <p role="status">
            {t(
              saved.dataset_id
                ? "memoryCaptureSavedDataset"
                : "memoryCaptureSavedGlobal",
              { dataset: saved.dataset_id ?? "" },
            )}
          </p>
          <p className="memory-capture-content">{saved.content}</p>
          <Button onClick={onClose}>{t("memoryCaptureClose")}</Button>
        </>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <label htmlFor={`${id}-content`}>{t("memoryContent")}</label>
          <textarea
            ref={input}
            id={`${id}-content`}
            value={content}
            required
            maxLength={6000}
            disabled={busy}
            onChange={(event) => {
              setContent(event.target.value);
            }}
          />
          <label htmlFor={`${id}-scope`}>{t("memoryScope")}</label>
          <Select
            id={`${id}-scope`}
            value={scope}
            disabled={busy}
            onChange={(event) => {
              setScope(event.target.value);
            }}
          >
            <option value="">{t("memoryGlobal")}</option>
            {datasetId && (
              <option value={datasetId}>
                {t("memoryCaptureDataset", { dataset: datasetId })}
              </option>
            )}
          </Select>
          {error && (
            <p role="alert" className="error-text">
              {error}
            </p>
          )}
          <div className="memory-capture-actions">
            <Button disabled={busy} onClick={onClose}>
              {t("memoryCaptureCancel")}
            </Button>
            <Button
              type="submit"
              variant="primary"
              disabled={busy || !content.trim() || content.trim().length > 6000}
            >
              {t(busy ? "memoryCaptureSaving" : "memoryCaptureSave")}
            </Button>
          </div>
        </form>
      )}
    </dialog>,
    document.body,
  );
}
