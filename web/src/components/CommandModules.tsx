import { useI18n } from "../i18n/useI18n";

import { Icon } from "./Icon";

import type { ModuleCommand } from "../app/navigationCommands";

export function CommandModules({
  commands,
  query,
  onNavigate,
}: {
  commands: ModuleCommand[];
  query: string;
  onNavigate: (href: string) => void;
}) {
  const { t } = useI18n();
  if (!commands.length) return null;
  return (
    <details className="command-module-section" open={Boolean(query.trim())}>
      <summary>{t("cmdModules")}</summary>
      <nav className="command-modules" aria-label={t("cmdModules")}>
        {commands.map((command) => (
          <a
            key={command.href}
            href={command.href}
            onClick={(event) => {
              event.preventDefault();
              onNavigate(command.href);
            }}
          >
            <Icon name={command.icon} size={15} />
            <span>{command.label}</span>
            <small>{command.lane}</small>
          </a>
        ))}
      </nav>
    </details>
  );
}
