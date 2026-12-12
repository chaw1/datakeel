import { useState } from "react";

import { Button, EmptyState, Input, SegmentedTabs } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { DefinitionCard } from "./DefinitionCard";
import "./registry.css";

import type { OntologyRegistry } from "../../api/types";

const categories = [
  { id: "object_types", label: "objectTypes" },
  { id: "link_types", label: "linkTypes" },
  { id: "functions", label: "functions" },
  { id: "actions", label: "actions" },
] as const;
type Category = (typeof categories)[number]["id"];

export function RegistryBrowser({ registry }: { registry: OntologyRegistry }) {
  const { t } = useI18n();
  const [category, setCategory] = useState<Category>("object_types");
  const [cards, setCards] = useState(false);
  const [selected, setSelected] = useState("");
  const [query, setQuery] = useState("");
  const entries = registry[category].filter((entry) =>
    entry.id.toLowerCase().includes(query.toLowerCase()),
  );
  const current =
    entries.find((entry) => entry.id === selected) ?? entries.at(0);
  const fieldLabels = {
    object_types: "registryKey",
    link_types: "semantics",
    actions: "authScope",
    functions: "readScope",
  } as const;
  const label =
    categories.find((item) => item.id === category)?.label ?? "objectTypes";
  return (
    <div className="registry">
      <SegmentedTabs
        label={t("ontologyCategory")}
        activeId={category}
        onSelect={(id) => {
          setCategory(id);
          setSelected("");
        }}
        items={categories.map((item) => ({
          id: item.id,
          label: t(item.label),
          count: registry[item.id].length,
        }))}
      />
      <div className="registry-heading">
        <h2>
          {t("ontologyTypes")}{" "}
          <span className="count-pill">{entries.length}</span>
        </h2>
        <Input
          icon="search"
          wrapperClassName="search-field"
          aria-label={t("searchOntology")}
          placeholder={t("searchOntology")}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setSelected("");
          }}
        />
        <Button
          aria-pressed={cards}
          onClick={() => {
            setCards(!cards);
          }}
        >
          {t("registryCards")}
        </Button>
      </div>
      {cards ? (
        <div className="definition-grid">
          {entries.map((entry) => (
            <DefinitionCard
              key={`${category}:${entry.id}`}
              entry={entry}
              category={label}
            />
          ))}
        </div>
      ) : (
        current && (
          <div className="registry-layout">
            <div key={category} className="registry-scroll">
              <table aria-label={t("ontologyTypes")}>
                <thead>
                  <tr>
                    <th scope="col">{t("assetNameSort")}</th>
                    <th scope="col">{t("version")}</th>
                    <th scope="col">{t(fieldLabels[category])}</th>
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry) => (
                    <tr
                      key={entry.id}
                      data-active={current.id === entry.id || undefined}
                    >
                      <td>
                        <button
                          type="button"
                          aria-pressed={current.id === entry.id}
                          onClick={() => {
                            setSelected(entry.id);
                          }}
                        >
                          {entry.id}
                        </button>
                      </td>
                      <td>{entry.version}</td>
                      <td>
                        {"identity_mapping" in entry
                          ? entry.identity_mapping.id_field
                          : "semantics" in entry
                            ? entry.semantics
                            : "read_scope" in entry
                              ? entry.read_scope
                              : entry.auth_scope}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div aria-live="polite">
              <DefinitionCard
                key={category + ":" + current.id}
                entry={current}
                category={label}
              />
            </div>
          </div>
        )
      )}
      {!entries.length && <EmptyState card title={t("noRegistryEntries")} />}
    </div>
  );
}
