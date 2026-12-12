import { useEffect, useRef, useState } from "react";

import { Button, Input } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

const DEBOUNCE_MS = 300;

/** Filter the current task view by sample relative path or file name on the server. */
export function TaskSearch({
  value,
  onSearch,
  onEditing,
  disabled,
}: {
  value: string;
  onSearch: (text: string) => void;
  onEditing?: (pending: boolean) => void;
  disabled?: boolean;
}) {
  const { t } = useI18n();
  const [text, setText] = useState(value);
  const latest = useRef(onSearch);
  useEffect(() => () => onEditing?.(false), [onEditing]);
  useEffect(() => {
    latest.current = onSearch;
  }, [onSearch]);
  useEffect(() => {
    if (text.trim() === value.trim()) return;
    const timer = setTimeout(() => {
      onEditing?.(false);
      latest.current(text);
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [text, value, onEditing]);
  return (
    <div className="wb-task-search">
      <label>
        <span className="sr-only">{t("wbSearchTasks")}</span>
        <Input
          type="search"
          value={text}
          disabled={disabled}
          maxLength={200}
          placeholder={t("wbSearchPlaceholder")}
          onChange={(event) => {
            setText(event.target.value);
            onEditing?.(event.target.value.trim() !== value.trim());
          }}
        />
      </label>
      {text && (
        <Button
          aria-label={t("wbResetFilter")}
          title={t("wbResetFilter")}
          variant="ghost"
          icon="close"
          disabled={disabled}
          onClick={() => {
            setText("");
            onEditing?.(false);
            onSearch("");
          }}
        />
      )}
    </div>
  );
}
