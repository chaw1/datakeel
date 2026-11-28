import { useState } from "react";

const VIEW_KEY = "datakeel.sidebar.view";

function readAllModules() {
  try {
    return localStorage.getItem(VIEW_KEY) === "all";
  } catch {
    return false;
  }
}

export function useNavigationFocus() {
  const [allModules, setAllModules] = useState(readAllModules);

  function toggleModules() {
    const next = !allModules;
    setAllModules(next);
    try {
      localStorage.setItem(VIEW_KEY, next ? "all" : "focused");
    } catch {
      /* Keep navigation usable when browser storage is unavailable. */
    }
  }

  return { allModules, toggleModules };
}
