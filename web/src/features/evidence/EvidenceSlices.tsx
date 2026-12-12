import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { EvidenceSlicesEditor } from "./EvidenceSlicesEditor";
import { EvidenceSlicesToolbar } from "./EvidenceSlicesToolbar";
import {
  exportSlice,
  MAX_IMPORT_BYTES,
  MAX_NAME_LENGTH,
  MAX_SLICES,
  SliceError,
} from "./sliceSchema";
import {
  deleteSlice,
  importSlice,
  readSlices,
  renameSlice,
  resetCorruptSlices,
  saveSlice,
  sliceStorageKey,
  withSliceLock,
} from "./sliceStore";
import "./evidence-slices.css";

import type { SliceEditor } from "./EvidenceSlicesEditor";
import type { EvidenceFilters } from "./query";
import type { SavedSlice, SliceErrorCode } from "./sliceSchema";
import type { MessageKey } from "../../i18n/en";

type Library = { items: SavedSlice[]; error: SliceErrorCode | null };

function errorCode(error: unknown): SliceErrorCode {
  return error instanceof SliceError ? error.code : "storageDenied";
}

function readLibrary(datasetId: string): Library {
  try {
    return { items: readSlices(datasetId), error: null };
  } catch (error) {
    return { items: [], error: errorCode(error) };
  }
}

const completed = {
  save: "evSlicesSaved",
  rename: "evSlicesRenamed",
  import: "evSlicesImported",
  delete: "evSlicesDeleted",
  reset: "evSlicesReset",
} as const;

export function EvidenceSlices({
  datasetId,
  filters,
  onLoad,
}: {
  datasetId: string;
  filters: EvidenceFilters;
  onLoad: (filters: EvidenceFilters) => void;
}) {
  const { t } = useI18n();
  const id = useId();
  const [library, setLibrary] = useState(() => readLibrary(datasetId));
  const [choice, setChoice] = useState("");
  const [open, setOpen] = useState(false);
  const [editor, setEditor] = useState<SliceEditor | null>(null);
  const [problem, setProblem] = useState<
    SliceErrorCode | "sliceChanged" | null
  >(null);
  const [status, setStatus] = useState<MessageKey | null>(null);
  const [busy, setBusy] = useState(false);
  const pendingFocus = useRef("");
  const name = library.items.some((slice) => slice.name === choice)
    ? choice
    : (library.items[0]?.name ?? "");
  const error = problem ?? library.error;

  useEffect(() => {
    function sync(event: StorageEvent) {
      if (event.key === null || event.key === sliceStorageKey(datasetId)) {
        setLibrary(readLibrary(datasetId));
        setProblem(null);
        setStatus(null);
      }
    }
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener("storage", sync);
    };
  }, [datasetId]);

  useLayoutEffect(() => {
    if (!editor && pendingFocus.current) {
      const target = document.getElementById(id + "-" + pendingFocus.current);
      const focusable = target?.matches(":disabled") ? null : target;
      (focusable ?? document.getElementById(id + "-toggle"))?.focus();
      pendingFocus.current = "";
    }
  }, [editor, id, library]);

  function retry() {
    const next = readLibrary(datasetId);
    if (open && !next.error)
      pendingFocus.current = next.items.length ? "select" : "save";
    setLibrary(next);
    setProblem(null);
    setStatus(null);
  }

  function fail(reason: unknown) {
    setLibrary(readLibrary(datasetId));
    setProblem(errorCode(reason));
    setStatus(null);
  }

  function currentSlice() {
    const items = readSlices(datasetId);
    const slice = items.find((item) => item.name === name);
    if (!slice) throw new SliceError("missingSlice");
    setLibrary({ items, error: null });
    return slice;
  }

  function load() {
    try {
      const slice = currentSlice();
      onLoad(slice.filters);
      setProblem(null);
      setStatus("evSlicesLoaded");
    } catch (reason) {
      fail(reason);
    }
  }

  function edit(mode: SliceEditor["mode"]) {
    try {
      const original = ["export", "rename", "delete"].includes(mode)
        ? exportSlice(currentSlice())
        : "";
      const initial =
        mode === "export" ? original : mode === "rename" ? name : "";
      setProblem(null);
      setStatus(null);
      setEditor({ mode, initial, name, original });
    } catch (reason) {
      fail(reason);
    }
  }

  function cancel() {
    pendingFocus.current = editor?.mode ?? "toggle";
    setEditor(null);
    setProblem(null);
  }

  async function submit(text: string) {
    if (!editor || editor.mode === "export" || busy) return;
    const mode = editor.mode;
    setBusy(true);
    try {
      const items = await withSliceLock(datasetId, () => {
        if (mode === "rename" || mode === "delete") {
          const target = readSlices(datasetId).find(
            (slice) => slice.name === editor.name,
          );
          if (!target || exportSlice(target) !== editor.original) return null;
        }
        switch (mode) {
          case "save":
            return saveSlice(datasetId, text, filters);
          case "rename":
            return renameSlice(datasetId, editor.name, text);
          case "delete":
            return deleteSlice(datasetId, editor.name);
          case "import":
            return importSlice(datasetId, text);
          case "reset":
            return resetCorruptSlices(datasetId);
        }
      });
      if (!items) {
        const latest = readLibrary(datasetId);
        setLibrary(latest);
        setProblem("sliceChanged");
        pendingFocus.current = latest.items.length ? "select" : "save";
        setEditor(null);
        return;
      }
      setChoice(mode === "import" ? (items.at(-1)?.name ?? "") : text);
      setLibrary({ items, error: null });
      setStatus(completed[mode]);
      setProblem(null);
      pendingFocus.current = items.length ? "select" : "save";
      setEditor(null);
    } catch (reason) {
      fail(reason);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="evidence-slices" aria-labelledby={id + "-toggle"}>
      <div className="evidence-slice-heading">
        <Button
          id={id + "-toggle"}
          icon="chevron"
          variant="link"
          aria-expanded={open}
          aria-controls={id + "-body"}
          disabled={busy}
          onClick={() => {
            if (!open) retry();
            setOpen(!open);
            setEditor(null);
            setProblem(null);
            setStatus(null);
          }}
        >
          {t("evSlicesTitle")}
          {!library.error && (
            <span className="evidence-slice-count" aria-hidden="true">
              {library.items.length}
            </span>
          )}
        </Button>
        {open && <span>{t("evSlicesLive")}</span>}
      </div>
      <div id={id + "-body"} hidden={!open}>
        {open && !editor && (
          <EvidenceSlicesToolbar
            id={id}
            items={library.items}
            name={name}
            error={library.error}
            onRetry={retry}
            onChoose={(value) => {
              setChoice(value);
              setProblem(null);
              setStatus(null);
            }}
            onLoad={load}
            onEdit={edit}
          />
        )}
        {open && editor && (
          <EvidenceSlicesEditor
            editor={editor}
            busy={busy}
            errorId={
              problem &&
              !problem.startsWith("storage") &&
              problem !== "limitReached" &&
              (editor.mode === "import" ||
                problem === "invalidName" ||
                problem === "duplicateName")
                ? id + "-error"
                : undefined
            }
            onCancel={cancel}
            onSubmit={(text) => {
              void submit(text);
            }}
          />
        )}
      </div>
      {error && (
        <p
          className="error-banner"
          id={id + "-error"}
          role="alert"
          aria-label={t("evSlicesError")}
        >
          {t(`evSlicesError_${error}`, {
            maxCount: MAX_SLICES,
            maxName: MAX_NAME_LENGTH,
            maxKiB: MAX_IMPORT_BYTES / 1024,
          })}
        </p>
      )}
      {status && (
        <p className="evidence-slice-status" role="status">
          {t(status)}
        </p>
      )}
    </section>
  );
}
