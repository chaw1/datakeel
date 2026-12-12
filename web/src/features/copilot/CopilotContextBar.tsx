import { useI18n } from "../../i18n/useI18n";

import type { ContextChip } from "./pageContext";
import type { MessageKey } from "../../i18n/en";

const labels: Partial<Record<string, MessageKey>> = {
  dataset: "dataset",
  version: "kgVersion",
  files: "filesTab",
  file: "objFile",
  table: "objTable",
  column: "objColumn",
  action_run: "objAction",
  metric: "objMetric",
  term: "objTerm",
  project: "wbProject",
  package: "wbPackage",
  task: "graphTask",
  label_set: "copilotLabelSet",
  view: "copilotPageLabel",
};

/** Display active workspace context chips and allow pausing context attachment. */
export function CopilotContextBar({
  chips,
  unavailable,
  enabled,
  onToggle,
}: {
  chips: ContextChip[];
  unavailable?: boolean;
  enabled: boolean;
  onToggle: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      className="copilot-context"
      data-paused={!enabled ? "true" : undefined}
    >
      <div className="copilot-context-row">
        <span className="eyebrow">{t("copilotContextLabel")}</span>
        <button
          type="button"
          className="text-button copilot-context-toggle"
          aria-pressed={enabled}
          onClick={onToggle}
        >
          {t(enabled ? "copilotContextUse" : "copilotContextPaused")}
        </button>
      </div>
      {unavailable && enabled ? (
        <p role="status">{t("copilotSelectionPending")}</p>
      ) : (
        <div className="copilot-chips" aria-live="polite">
          {chips.length ? (
            chips.map((chip) => {
              const label = labels[chip.key];
              const value = chip.valueKey ? t(chip.valueKey) : chip.value;
              return (
                <span className="badge gray copilot-chip" key={chip.key}>
                  <span>{label ? t(label) : chip.key}</span>
                  <strong title={value}>{value}</strong>
                </span>
              );
            })
          ) : (
            <span className="badge gray copilot-chip">
              {t("copilotContextGlobal")}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
