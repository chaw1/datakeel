import { navGroups } from "./navigation";

import type { Translate } from "../i18n/context";

export function moduleCommands(query: string, t: Translate) {
  const term = query.trim().toLocaleLowerCase();
  return navGroups.flatMap((group) =>
    group.items
      .filter((item) =>
        `${item.id} ${t(item.label)} ${t(group.label)}`
          .toLocaleLowerCase()
          .includes(term),
      )
      .map((item) => ({
        href: `#/${item.id}`,
        label: t(item.label),
        lane: t(group.label),
        icon: item.icon,
      })),
  );
}

export type ModuleCommand = ReturnType<typeof moduleCommands>[number];
