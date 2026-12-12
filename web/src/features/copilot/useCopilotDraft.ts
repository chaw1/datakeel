import { useState } from "react";

function save(saved: string[], text: string) {
  return !text.trim() || saved.includes(text) ? saved : [...saved, text];
}

/** Keep unsent text in this drawer only. A new search prompt takes precedence. */
export function useCopilotDraft(prompt: string) {
  const [draft, setDraft] = useState({
    prompt,
    value: prompt,
    restored: false,
    saved: [] as string[],
  });
  if (draft.prompt !== prompt) {
    if (prompt && draft.value !== prompt)
      setDraft({
        prompt,
        value: prompt,
        restored: false,
        saved: save(draft.saved, draft.value).filter((item) => item !== prompt),
      });
    else setDraft({ ...draft, prompt });
  }
  function recover(text: string) {
    setDraft((current) =>
      current.value && current.value !== text
        ? { ...current, saved: save(current.saved, text) }
        : { ...current, value: text, restored: true },
    );
  }
  function swap() {
    setDraft((current) => {
      const [value, ...others] = current.saved;
      if (!value) return current;
      return {
        ...current,
        value,
        restored: true,
        saved: save(others, current.value),
      };
    });
  }
  return {
    value: draft.value,
    onChange: (value: string) => {
      setDraft((current) => ({ ...current, value, restored: false }));
    },
    restored: draft.restored,
    savedCount: draft.saved.length,
    recover,
    swap,
  };
}
