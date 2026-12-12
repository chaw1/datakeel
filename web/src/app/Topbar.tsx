import { CommandPalette } from "../components/CommandPalette";
import { Icon } from "../components/Icon";
import { Select } from "../components/ui";
import { CopilotTrigger } from "../features/copilot/CopilotTrigger";
import { useI18n } from "../i18n/useI18n";

import { ActorBadge } from "./ActorBadge";
import { Breadcrumbs } from "./Breadcrumbs";
import { PaletteControl } from "./PaletteControl";
import { ThemeControl } from "./ThemeControl";
import { useNavigationLayout } from "./useNavigationLayout";

import type { Page } from "./navigation";
import type { ActorIdentity } from "./useActorIdentity";
import type { Dataset } from "../api/types";
import type { ObjectKind, ObjectTab } from "../features/object/navigation";

export function Topbar({
  page,
  navigate,
  selected,
  objectName,
  objectKind,
  objectTab,
  params,
  identity,
  copilotOpen = false,
  onToggleCopilot,
  onOpenCopilot,
}: {
  page: Page;
  navigate: (page: Page) => void;
  selected?: Dataset;
  objectName?: string;
  objectKind?: ObjectKind;
  objectTab?: ObjectTab;
  params?: URLSearchParams;
  identity?: ActorIdentity;
  copilotOpen?: boolean;
  onToggleCopilot?: () => void;
  onOpenCopilot?: (prompt: string) => void;
}) {
  const { t, locale, setLocale } = useI18n();
  const layout = useNavigationLayout();
  return (
    <header className="topbar">
      <Breadcrumbs
        page={page}
        navigate={navigate}
        selected={selected}
        objectName={objectName}
        objectKind={objectKind}
        objectTab={objectTab}
        params={params}
      />
      <div className="topbar-right">
        <CommandPalette onOpenCopilot={onOpenCopilot} />
        {onToggleCopilot && (
          <CopilotTrigger open={copilotOpen} onToggle={onToggleCopilot} />
        )}
        <div className="preferences">
          <div title={t("palette")}>
            <Icon name="palette" size={17} />
            <PaletteControl />
          </div>
          <div title={t("theme")}>
            <Icon name="contrast" size={17} />
            <ThemeControl />
          </div>
          <div title={t("language")}>
            <span aria-hidden="true">
              {locale === "zh" ? t("localeShortZh") : "EN"}
            </span>
            <Select
              size="sm"
              aria-label={t("language")}
              value={locale}
              onBlur={(event) => {
                setLocale(event.target.value === "zh" ? "zh" : "en");
              }}
              onChange={(event) => {
                setLocale(event.target.value === "zh" ? "zh" : "en");
              }}
            >
              <option value="en">{t("english")}</option>
              <option value="zh">{t("chinese")}</option>
            </Select>
          </div>
        </div>
        {layout !== "drawer" && <ActorBadge identity={identity} />}
      </div>
    </header>
  );
}
