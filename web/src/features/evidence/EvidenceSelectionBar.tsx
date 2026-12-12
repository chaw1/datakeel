import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

export function EvidenceSelectionBar({
  count,
  disabled,
  busy,
  onAction,
  onClear,
}: {
  count: number;
  disabled: boolean;
  busy: boolean;
  onClear: () => void;
  onAction: (
    action:
      "create_version_from_selection" | "quarantine_files" | "delete_files",
  ) => void;
}) {
  const { t } = useI18n();
  const isComposing = useCompositionGuard();
  return (
    <div className="evidence-selection-bar">
      <div>
        <strong role="status">{t("evSelected", { count })}</strong>
        <Button variant="link" disabled={busy} onClick={onClear}>
          {t("evClearSelection")}
        </Button>
      </div>
      <div>
        {(
          [
            ["create_version_from_selection", "evCreateVersion"],
            ["quarantine_files", "evQuarantine"],
            ["delete_files", "evDelete"],
          ] as const
        ).map(([action, label]) => (
          <Button
            variant={
              action === "delete_files"
                ? "danger"
                : action === "create_version_from_selection"
                  ? "primary"
                  : "secondary"
            }
            key={action}
            disabled={disabled}
            onKeyDown={(event) => {
              if (isComposing(event.nativeEvent)) event.preventDefault();
            }}
            onClick={() => {
              if (!isComposing()) onAction(action);
            }}
          >
            {t(busy ? "evBusy" : label)}
          </Button>
        ))}
      </div>
    </div>
  );
}
