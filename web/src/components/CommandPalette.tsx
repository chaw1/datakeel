import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { get } from "../api/client";
import { moduleCommands } from "../app/navigationCommands";
import { kindLabels } from "../features/object/descriptors";
import { objectHref } from "../features/object/navigation";
import { localizedObjectName } from "../i18n/graphCatalogNames";
import { useI18n } from "../i18n/useI18n";
import { useCompositionGuard } from "../lib/useCompositionGuard";
import { useResource } from "../lib/useResource";

import { CommandModules } from "./CommandModules";
import { CommandObjectResults } from "./CommandObjectResults";
import { CommandPaletteFooter } from "./CommandPaletteFooter";
import { Icon } from "./Icon";
import { ResourceState } from "./ResourceState";
import "./command-palette.css";

import type { components } from "../api/generated";
import type { KeyboardEvent } from "react";

type SearchResult = components["schemas"]["SearchResult"];
const identity =
  /^(?:[\da-f]{8}|[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12})$/i;

export function CommandPalette({
  onNavigate,
  onOpenCopilot,
}: {
  onNavigate?: (href: string) => void;
  onOpenCopilot?: (prompt: string) => void;
}) {
  const { t, locale } = useI18n();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [chosen, setChosen] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const modal = useRef<HTMLDialogElement>(null);
  const backdropPress = useRef(false);
  const pasteRevision = useRef(0);
  const isComposing = useCompositionGuard();
  const resource = useResource<SearchResult[]>(
    open
      ? `/api/search?${new URLSearchParams({ q: query, limit: "40" })}`
      : null,
  );
  const items = resource.value ?? [];
  const modules = moduleCommands(query, t);
  const index = Math.min(chosen, Math.max(0, items.length - 1));
  const selected = items.at(index);

  function navigate(href: string) {
    if (isComposing()) return;
    setOpen(false);
    setQuery("");
    setChosen(0);
    pasteRevision.current++;
    if (onNavigate) onNavigate(href);
    else window.location.hash = href;
  }
  function openObject(item: SearchResult) {
    navigate(
      objectHref({
        kind: item.kind,
        id: item.id,
        datasetId: item.dataset_id ?? undefined,
        versionId: item.version_id ?? undefined,
        tab: "relations",
      }),
    );
  }
  function objectPrompt(item: SearchResult) {
    return t("cmdPrompt", {
      name: localizedObjectName(
        item.kind,
        item.name,
        locale,
        item.english_name,
      ),
      kind: t(kindLabels[item.kind]),
      id: item.id,
    });
  }
  function startConversation(item: SearchResult) {
    const prompt = objectPrompt(item);
    navigate(
      `#/agent?${new URLSearchParams({ prompt, ...(item.dataset_id ? { dataset: item.dataset_id } : {}) })}`,
    );
  }
  function askInCopilot(item: SearchResult) {
    setOpen(false);
    onOpenCopilot?.(objectPrompt(item));
  }
  useEffect(() => {
    const key = (event: globalThis.KeyboardEvent) => {
      if (event.defaultPrevented || isComposing(event)) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        if (document.querySelector("dialog[open]:not(.command-overlay)"))
          return;
        event.preventDefault();
        setOpen((current) => !current);
      }
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("keydown", key);
    };
  }, [isComposing]);
  useLayoutEffect(() => {
    const dialog = modal.current;
    if (!open || !dialog) return;
    const previous = document.activeElement;
    const pendingPaste = pasteRevision;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    input.current?.focus();
    return () => {
      pendingPaste.current++;
      if (typeof dialog.close === "function") dialog.close();
      if (previous instanceof HTMLElement && previous.isConnected)
        previous.focus({ preventScroll: true });
    };
  }, [open]);
  function listKey(event: KeyboardEvent<HTMLInputElement>) {
    if (isComposing(event.nativeEvent)) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const offset = event.key === "ArrowDown" ? 1 : -1;
      const next = (index + offset + items.length) % Math.max(items.length, 1);
      setChosen(next);
      document
        .getElementById(`command-option-${String(next)}`)
        ?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && selected) {
      event.preventDefault();
      openObject(selected);
    } else if (event.key === "Enter" && query.trim() && modules[0]) {
      event.preventDefault();
      navigate(modules[0].href);
    }
  }
  function dialogKey(event: KeyboardEvent<HTMLElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      if (!isComposing(event.nativeEvent)) setOpen(false);
    }
    if (event.key === "Tab" && !isComposing(event.nativeEvent)) {
      const nodes = Array.from(
        modal.current?.querySelectorAll<HTMLElement>(
          'input,button:not([tabindex="-1"]),a[href],summary',
        ) ?? [],
      ).filter(
        (node) =>
          node.tagName === "SUMMARY" || !node.closest("details:not([open])"),
      );
      const first = nodes.at(0);
      const last = nodes.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
  }
  async function paste(value: string) {
    setQuery(value);
    setChosen(0);
    const revision = ++pasteRevision.current;
    if (!identity.test(value) || isComposing()) return;
    try {
      const results = await get<SearchResult[]>(
        `/api/search?${new URLSearchParams({ q: value, limit: "100" })}`,
      );
      const matches = results.filter((item) =>
        item.id.toLowerCase().startsWith(value.toLowerCase()),
      );
      if (
        revision === pasteRevision.current &&
        matches.length === 1 &&
        !isComposing()
      )
        openObject(matches[0]);
    } catch {
      /* The normal search response provides a retry action. */
    }
  }
  return (
    <>
      <button
        className="command-trigger"
        aria-haspopup="dialog"
        aria-label={t("cmdOpen")}
        onClick={(event) => {
          if (isComposing()) return;
          event.currentTarget.focus();
          setOpen(true);
        }}
      >
        <Icon name="search" size={15} />
        <span>{t("cmdOpen")}</span>
        <kbd>{t("cmdShortcut")}</kbd>
      </button>
      {open && (
        <dialog
          className="command-overlay"
          aria-modal="true"
          aria-labelledby="command-title"
          ref={modal}
          onKeyDown={dialogKey}
          onPointerDown={(e) => {
            backdropPress.current =
              e.button === 0 && e.target === e.currentTarget;
          }}
          onPointerUp={(event) => {
            if (
              backdropPress.current &&
              event.target === event.currentTarget &&
              !isComposing()
            )
              setOpen(false);
          }}
          onCancel={(event) => {
            event.preventDefault();
            if (!isComposing()) setOpen(false);
          }}
        >
          <div className="command-dialog">
            <header>
              <h2 id="command-title">{t("cmdTitle")}</h2>
              <button
                className="icon-button"
                aria-label={t("cmdClose")}
                onClick={() => {
                  if (!isComposing()) setOpen(false);
                }}
              >
                <Icon name="close" />
              </button>
            </header>
            <input
              ref={input}
              role="combobox"
              aria-label={t("cmdSearch")}
              aria-expanded="true"
              aria-controls="command-options"
              aria-activedescendant={
                selected ? `command-option-${String(index)}` : undefined
              }
              autoComplete="off"
              maxLength={200}
              value={query}
              placeholder={t("cmdPlaceholder")}
              onKeyDown={listKey}
              onChange={(event) => {
                pasteRevision.current++;
                setQuery(event.target.value);
                setChosen(0);
              }}
              onPaste={(event) => {
                if (isComposing()) return;
                const value = event.clipboardData.getData("text").trim();
                if (!identity.test(value)) return;
                event.preventDefault();
                void paste(value);
              }}
            />
            <div className="command-results">
              <ResourceState
                loading={resource.loading}
                error={resource.error}
                onRetry={resource.reload}
              />
              <CommandObjectResults
                items={items}
                index={index}
                onChoose={setChosen}
                onOpen={openObject}
              />
              {!resource.loading && !items.length && (
                <p className="empty-state">{t("cmdEmpty")}</p>
              )}
              <CommandModules
                commands={modules}
                query={query}
                onNavigate={navigate}
              />
            </div>
            <CommandPaletteFooter
              selected={selected}
              onStartConversation={startConversation}
              onOpenCopilot={onOpenCopilot ? askInCopilot : undefined}
            />
          </div>
        </dialog>
      )}
    </>
  );
}
