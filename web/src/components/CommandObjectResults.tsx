import { kindLabels } from "../features/object/descriptors";
import { localizedObjectName } from "../i18n/graphCatalogNames";
import { useI18n } from "../i18n/useI18n";
import { shortId } from "../lib/format";

import type { components } from "../api/generated";

type SearchResult = components["schemas"]["SearchResult"];

export function CommandObjectResults({
  items,
  index,
  onChoose,
  onOpen,
}: {
  items: SearchResult[];
  index: number;
  onChoose: (index: number) => void;
  onOpen: (item: SearchResult) => void;
}) {
  const { t, locale } = useI18n();
  return (
    <ul id="command-options" role="listbox" aria-label={t("cmdTitle")}>
      {items.map((item, position) => (
        <li key={`${item.kind}:${item.id}`} role="presentation">
          <button
            id={`command-option-${String(position)}`}
            role="option"
            aria-selected={position === index}
            tabIndex={-1}
            onMouseEnter={() => {
              onChoose(position);
            }}
            onClick={() => {
              onOpen(item);
            }}
          >
            <span className="command-kind">{t(kindLabels[item.kind])}</span>
            <span className="command-name">
              {localizedObjectName(
                item.kind,
                item.name,
                locale,
                item.english_name,
              )}
            </span>
            <code title={item.id}>{shortId(item.id)}</code>
          </button>
        </li>
      ))}
    </ul>
  );
}
