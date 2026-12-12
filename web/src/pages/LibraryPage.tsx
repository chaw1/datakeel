import { useRef, useState } from "react";

import { Button, EmptyState, Input, PageHeader } from "../components/ui";
import { BrowserImport } from "../features/browserImport/BrowserImport";
import { LibraryItem } from "../features/library/LibraryItem";
import { objectHref } from "../features/object/navigation";
import { useI18n } from "../i18n/useI18n";
import "../features/library/library.css";

import type { Dataset } from "../api/types";
import type { Page } from "../app/navigation";
import type { DatasetSummary } from "../app/useDashboard";
export function LibraryPage({
  datasets,
  summaries = [],
  loading,
  setRefresh,
  setSelectedId,
}: {
  datasets: Dataset[];
  summaries?: DatasetSummary[];
  loading: boolean;
  setRefresh: React.Dispatch<React.SetStateAction<number>>;
  setSelectedId: (id: string) => void;
  navigate: (page: Page) => void;
}) {
  const { t, locale } = useI18n();
  const [search, setSearch] = useState("");
  const [showImport, setShowImport] = useState(false);
  const [cards, setCards] = useState(false);
  const tools = useRef<HTMLDivElement>(null);
  const term = search.trim().toLowerCase();
  const matched = datasets.filter((item) =>
    item.name.toLowerCase().includes(term),
  );
  const scores = new Map(
    summaries.map((item) => [item.id, item.quality_score]),
  );
  const files = datasets.reduce((sum, item) => sum + item.file_count, 0);
  return (
    <>
      <PageHeader
        title={t("datasetCountTitle", { count: datasets.length })}
        actions={
          <>
            {!showImport && (
              <Button
                icon="image"
                variant="primary"
                onClick={() => {
                  setShowImport(true);
                }}
              >
                {t("importImages")}
              </Button>
            )}
            <Button
              icon="refresh"
              iconSize={16}
              onClick={() => {
                setRefresh((value) => value + 1);
              }}
            >
              {t("refresh")}
            </Button>
          </>
        }
      />
      {showImport && (
        <BrowserImport
          onCancel={() => {
            setShowImport(false);
          }}
          onDone={(id) => {
            setShowImport(false);
            setSelectedId(id);
            setRefresh((value) => value + 1);
            window.location.hash = objectHref({
              kind: "dataset",
              id,
              tab: "versions",
            });
          }}
        />
      )}
      {datasets.length > 0 && (
        <>
          <div className="library-toolbar" ref={tools}>
            <Input
              type="search"
              icon="search"
              aria-label={t("searchDatasets")}
              placeholder={t("findADataset")}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
            />
            <span role="status" aria-atomic="true" className="library-count">
              {term ? (
                <>
                  {matched.length} / {datasets.length}
                </>
              ) : (
                <>
                  {t("filesInYourLibrary")}{" "}
                  <strong>{files.toLocaleString(locale)}</strong>
                </>
              )}
            </span>
            <div
              className="library-switch"
              role="group"
              aria-label={t("libraryLayout")}
            >
              <Button
                icon="menu"
                aria-pressed={!cards}
                onClick={() => {
                  setCards(false);
                }}
              >
                {t("libraryList")}
              </Button>
              <Button
                icon="grid"
                aria-pressed={cards}
                onClick={() => {
                  setCards(true);
                }}
              >
                {t("libraryCards")}
              </Button>
            </div>
          </div>
          {matched.length ? (
            <div
              className="library-results"
              data-layout={cards ? "cards" : "list"}
            >
              {matched.map((item) => (
                <LibraryItem
                  key={item.id}
                  item={item}
                  score={scores.get(item.id)}
                  onSelect={setSelectedId}
                />
              ))}
            </div>
          ) : (
            <EmptyState
              card
              icon="search"
              title={t("libraryNoResults")}
              description={t("librarySearchHint")}
              action={
                <Button
                  onClick={() => {
                    setSearch("");
                    tools.current?.querySelector("input")?.focus();
                  }}
                >
                  {t("libraryClear")}
                </Button>
              }
            />
          )}
        </>
      )}
      {!datasets.length && !showImport && (
        <EmptyState
          card
          icon="database"
          title={loading ? t("openingYourWorkspace") : t("yourLibraryIsReady")}
          description={
            loading ? t("connectingToTheLocalApi") : t("importFolderHint")
          }
        />
      )}
    </>
  );
}
