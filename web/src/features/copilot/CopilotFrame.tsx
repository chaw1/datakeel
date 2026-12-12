import { useLayoutEffect, useRef, useSyncExternalStore } from "react";

import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

import type { ReactNode } from "react";

const query = "(max-width: 880px)";
function subscribe(callback: () => void) {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const media = window.matchMedia(query);
  media.addEventListener("change", callback);
  return () => {
    media.removeEventListener("change", callback);
  };
}
function isNarrow() {
  return (
    typeof window.matchMedia === "function" && window.matchMedia(query).matches
  );
}

export function CopilotFrame({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const narrow = useSyncExternalStore(subscribe, isNarrow);
  const root = useRef<HTMLDivElement>(null);
  const composing = useCompositionGuard();
  useLayoutEffect(() => {
    const frame = root.current;
    if (!frame) return;
    const previous = document.activeElement;
    const trigger = document.querySelector<HTMLElement>(
      '[aria-controls="copilot-drawer"]',
    );
    const background = narrow
      ? Array.from(frame.parentElement?.children ?? []).filter(
          (item): item is HTMLElement =>
            item instanceof HTMLElement && item !== frame && !item.inert,
        )
      : [];
    background.forEach((item) => {
      item.inert = true;
    });
    const close = frame.querySelector<HTMLButtonElement>(".copilot-close");
    close?.focus({ preventScroll: true });
    function isolate(event: KeyboardEvent) {
      if (
        !frame ||
        !narrow ||
        document.querySelector("dialog[open]") ||
        composing(event)
      )
        return;
      if (
        (event.metaKey || event.ctrlKey) &&
        ["b", "k"].includes(event.key.toLowerCase())
      ) {
        event.preventDefault();
        event.stopPropagation();
      }
      if (event.key !== "Tab") return;
      const controls = Array.from(
        frame.querySelectorAll<HTMLElement>(
          'a[href], button:enabled, input:enabled, textarea:enabled, select:enabled, summary, [tabindex="0"]',
        ),
      ).filter(
        (node) =>
          node.tabIndex >= 0 &&
          !node.closest("[hidden], [inert]") &&
          (node.tagName === "SUMMARY" || !node.closest("details:not([open])")),
      );
      const first = controls.at(0);
      const last = controls.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (
        (!event.shiftKey && document.activeElement === last) ||
        !frame.contains(document.activeElement)
      ) {
        event.preventDefault();
        first?.focus();
      }
    }
    document.addEventListener("keydown", isolate, true);
    return () => {
      document.removeEventListener("keydown", isolate, true);
      background.forEach((item) => {
        item.inert = false;
      });
      const target =
        previous instanceof HTMLElement &&
        previous !== document.body &&
        previous.isConnected &&
        !frame.contains(previous)
          ? previous
          : trigger;
      target?.focus({ preventScroll: true });
    };
  }, [narrow, composing]);
  return (
    <div
      ref={root}
      className="copilot-frame"
      role={narrow ? "dialog" : undefined}
      aria-modal={narrow || undefined}
      aria-label={narrow ? t("copilotTitle") : undefined}
    >
      <aside
        id="copilot-drawer"
        className="copilot-drawer"
        aria-label={t("copilotTitle")}
      >
        {children}
      </aside>
    </div>
  );
}
