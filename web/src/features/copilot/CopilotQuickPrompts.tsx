import { useI18n } from "../../i18n/useI18n";

import { getQuickPrompts } from "./quickPrompts";

import type { CopilotContextSummary } from "./pageContext";
import type { ExecutionMode } from "../../api/types";
import type { Route } from "../../app/routing";

export function CopilotQuickPrompts({
  route,
  summary,
  busy,
  onSend,
}: {
  route: Route;
  summary: CopilotContextSummary;
  busy: boolean;
  onSend: (prompt: string, mode: ExecutionMode) => void;
}) {
  const { locale, t } = useI18n();
  return (
    <div
      className="copilot-starters"
      role="group"
      aria-label={t("copilotQuickPrompts")}
    >
      {getQuickPrompts(route, summary, locale).map((item) => (
        <button
          key={item.id}
          type="button"
          className="button subtle small"
          disabled={busy}
          onClick={() => {
            onSend(item.prompt, item.mode);
          }}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
