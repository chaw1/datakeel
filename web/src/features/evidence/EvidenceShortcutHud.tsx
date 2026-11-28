import { useI18n } from "../../i18n/useI18n";

export function EvidenceShortcutHud({
  current,
  total,
}: {
  current: number;
  total: number;
}) {
  const { t } = useI18n();
  return (
    <div className="evidence-shortcut-hud" aria-label={t("polishShortcuts")}>
      <span role="status">{t("polishReviewPosition", { current, total })}</span>
      <span>
        <kbd>{"K"}</kbd>
        <kbd>{"J"}</kbd>
        {t("polishNavigate")}
      </span>
      <span>
        <kbd>{"A"}</kbd>
        {t("polishAccept")}
      </span>
      <span>
        <kbd>{"R"}</kbd>
        {t("polishReject")}
      </span>
      <span>
        <kbd>{"Esc"}</kbd>
        {t("polishClose")}
      </span>
    </div>
  );
}
