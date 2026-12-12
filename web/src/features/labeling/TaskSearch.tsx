import { useEffect, useRef, useState } from "react";

import { Button, Input } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

const DEBOUNCE_MS = 300;

/** Filter the current task view by sample relative path or file name on the server. */
export function TaskSearch({
  value,
  onSearch,
}: {
  value: string;
  onSearch: (text: string) => void;
}) {
  const { t } = useI18n();
  const [text, setText] = useState(value);
  const latest = useRef(onSearch);
  useEffect(() => {
    latest.current = onSearch;
  }, [onSearch]);
  useEffect(() => {
    if (text.trim() === value.trim()) return;
    const timer = setTimeout(() => {
      latest.current(text);
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [text, value]);
  return (
    <div className="wb-task-search">
      <label>
        <span className="sr-only">{t("wbSearchTasks")}</span>
        <Input
          type="search"
          value={text}
          maxLength={200}
          placeholder={t("wbSearchPlaceholder")}
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
      </label>
      {text && (
        <Button
          aria-label={t("wbResetFilter")}
          title={t("wbResetFilter")}
          variant="ghost"
          icon="close"
          onClick={() => {
            setText("");
            onSearch("");
          }}
        />
      )}
    </div>
  );
}
