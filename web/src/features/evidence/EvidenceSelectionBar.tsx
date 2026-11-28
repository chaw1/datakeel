import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

export function EvidenceSelectionBar({
  count,
  disabled,
  busy,
  onAction,
}: {
  count: number;
  disabled: boolean;
  busy: boolean;
  onAction: (
    action:
      "create_version_from_selection" | "quarantine_files" | "delete_files",
  ) => void;
}) {
  const { t } = useI18n();
  const isComposing = useCompositionGuard();
  return (
    <div className="evidence-selection-bar">
      <strong>{t("evSelected", { count })}</strong>
      <div>
        {(
          [
            ["create_version_from_selection", "evCreateVersion"],
            ["quarantine_files", "evQuarantine"],
            ["delete_files", "evDelete"],
          ] as const
        ).map(([action, label]) => (
          <Button
            variant={action === "delete_files" ? "danger" : "secondary"}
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
