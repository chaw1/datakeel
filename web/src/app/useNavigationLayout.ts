import { useSyncExternalStore } from "react";

function matches(query: string) {
  return typeof window.matchMedia === "function"
    ? window.matchMedia(query)
    : undefined;
}

function layout() {
  if (matches("(max-width: 600px)")?.matches) return "drawer";
  return matches("(max-width: 880px)")?.matches ? "rail" : "desktop";
}
function subscribe(onChange: () => void) {
  const queries = [
    matches("(max-width: 600px)"),
    matches("(max-width: 880px)"),
  ];
  for (const query of queries) query?.addEventListener("change", onChange);
  return () => {
    for (const query of queries) query?.removeEventListener("change", onChange);
  };
}

export function useNavigationLayout() {
  return useSyncExternalStore(subscribe, layout);
}
