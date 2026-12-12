import { useEffect, useState } from "react";

import type { RefObject } from "react";

function focusToggle(root: HTMLDivElement | null) {
  root
    ?.querySelector<HTMLButtonElement>(".wb-drawer-toggle")
    ?.focus({ preventScroll: true });
}

/** Keep tablet disclosure independent of the user's desktop sidebar choice. */
export function useTaskDrawer(root: RefObject<HTMLDivElement | null>) {
  const [query] = useState(() =>
    typeof window.matchMedia === "function"
      ? window.matchMedia("(max-width: 1199px)")
      : null,
  );
  const [narrow, setNarrow] = useState(query?.matches ?? false);
  const [docked, setDocked] = useState(true);
  const [panel, setPanel] = useState(false);
  useEffect(() => {
    const resize = () => {
      setNarrow(query?.matches ?? false);
      setPanel(false);
    };
    query?.addEventListener("change", resize);
    return () => {
      query?.removeEventListener("change", resize);
    };
  }, [query]);
  const overlay = narrow && panel;
  useEffect(() => {
    const node = root.current;
    if (!overlay || !node) return;
    function dismiss(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.isComposing || event.defaultPrevented)
        return;
      event.preventDefault();
      setPanel(false);
      focusToggle(node);
    }
    node.addEventListener("keydown", dismiss);
    return () => {
      node.removeEventListener("keydown", dismiss);
    };
  }, [root, overlay]);
  return {
    drawerOpen: narrow ? panel : docked,
    overlay,
    dismissOverlay: () => {
      if (!query?.matches) return;
      setPanel(false);
      const node = root.current;
      if (node?.querySelector(".wb-drawer")?.contains(document.activeElement))
        focusToggle(node);
    },
    toggleDrawer: () => {
      if (narrow) setPanel(!panel);
      else setDocked(!docked);
    },
  };
}
