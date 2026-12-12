import { useId, useRef } from "react";

import { useI18n } from "../../i18n/useI18n";

import { workspaceTabs as tabs } from "./labels";

import type { ReactNode } from "react";

type Tab = keyof typeof tabs;
const keys = Object.keys(tabs) as Tab[];

export function KGTabs({
  tab,
  onChange,
  children,
}: {
  tab: Tab;
  onChange: (key: Tab) => void;
  children: ReactNode;
}) {
  const { t } = useI18n();
  const prefix = useId();
  const buttons = useRef<(HTMLButtonElement | null)[]>([]);
  return (
    <>
      <div className="kg-tabs" role="tablist" aria-label={t("kgNav")}>
        {keys.map((key, index) => (
          <button
            key={key}
            type="button"
            id={`${prefix}-tab-${key}`}
            ref={(el) => {
              buttons.current[index] = el;
            }}
            role="tab"
            aria-selected={tab === key}
            aria-controls={`${prefix}-panel-${key}`}
            tabIndex={tab === key ? 0 : -1}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing) return;
              const target = new Map([
                ["ArrowRight", (index + 1) % keys.length],
                ["ArrowLeft", (index + keys.length - 1) % keys.length],
                ["Home", 0],
                ["End", keys.length - 1],
              ]).get(event.key);
              if (target === undefined) return;
              event.preventDefault();
              onChange(keys[target]);
              buttons.current[target]?.focus();
            }}
            onClick={() => {
              onChange(key);
            }}
          >
            {t(tabs[key])}
          </button>
        ))}
      </div>
      {keys.map((key) => (
        <div
          key={key}
          id={`${prefix}-panel-${key}`}
          role="tabpanel"
          aria-labelledby={`${prefix}-tab-${key}`}
          hidden={tab !== key}
        >
          {tab === key && children}
        </div>
      ))}
    </>
  );
}
