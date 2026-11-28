import { useLayoutEffect, useRef, useState } from "react";

import { ResourceState } from "../../../components/ResourceState";
import { useI18n } from "../../../i18n/useI18n";
import { VersionSummary } from "../VersionSummary";

import { adjacentPage, categories, categoryLabel, pageSize } from "./diff";
import { DiffTable } from "./DiffTable";
import { FileReview } from "./FileReview";
import { ReviewEntry } from "./ReviewEntry";
import { useDiffPage } from "./useDiffPage";

import type { DiffFile, Page, Pair } from "./diff";
import type { WitnessReport } from "./witness";
import type { Version } from "../../../api/types";
import type { KeyboardEvent } from "react";

function rememberPosition(trigger: HTMLButtonElement) {
  const positions: { element: HTMLElement; top: number; left: number }[] = [];
  for (
    let element: HTMLElement | null = trigger.parentElement;
    element;
    element = element.parentElement
  ) {
    if (
      element.scrollHeight > element.clientHeight ||
      element.scrollWidth > element.clientWidth
    )
      positions.push({
        element,
        top: element.scrollTop,
        left: element.scrollLeft,
      });
  }
  return () => {
    trigger.focus({ preventScroll: true });
    for (const { element, top, left } of positions) {
      element.scrollTop = top;
      element.scrollLeft = left;
    }
  };
}

export function DiffReview({
  datasetId,
  pair,
  versions,
  onCandidate,
}: {
  datasetId: string;
  pair: Pair;
  versions: Version[];
  onCandidate?: (pair: Pair) => void;
}) {
  const { t } = useI18n();
  const [page, setPage] = useState<Page>({ category: "added", offset: 0 });
  const [changesOnly, setChangesOnly] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [opened, setOpened] = useState<DiffFile | null>(null);
  const [report, setReport] = useState<WitnessReport | null>(null);
  const resource = useDiffPage(datasetId, pair, page, t("erMismatch"));
  const diff = resource.value;
  const table = useRef<HTMLDivElement>(null);
  const restore = useRef<(() => void) | null>(null);
  const pendingFocus = useRef(0);

  useLayoutEffect(() => {
    if (!opened && restore.current) {
      restore.current();
      restore.current = null;
    }
  }, [opened]);
  useLayoutEffect(() => {
    if (!diff || !pendingFocus.current) return;
    const rows = table.current?.querySelectorAll<HTMLButtonElement>(
      "button[data-review-file]",
    );
    const index = pendingFocus.current > 0 ? 0 : (rows?.length ?? 0) - 1;
    rows?.[index]?.focus();
    pendingFocus.current = 0;
  }, [diff]);

  function changePage(next: Page, direction = 0) {
    pendingFocus.current = direction;
    setActiveId(null);
    setPage(next);
  }
  function target(direction: number) {
    if (!diff) return;
    if (page.category !== "unchanged" && diff.files.length) {
      const current = diff.files.findIndex((f) => f.file_id === activeId);
      const index =
        current < 0
          ? direction > 0
            ? 0
            : diff.files.length - 1
          : current + direction;
      if (index >= 0 && index < diff.files.length) return index;
    }
    return adjacentPage(diff, page, direction);
  }
  function move(direction: number) {
    const next = target(direction);
    if (typeof next === "number") {
      const buttons = table.current?.querySelectorAll<HTMLButtonElement>(
        "button[data-review-file]",
      );
      buttons?.item(next).focus();
    } else if (next) changePage(next, direction);
  }
  function shortcut(event: KeyboardEvent) {
    if (
      opened ||
      event.defaultPrevented ||
      event.altKey ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.nativeEvent.isComposing
    )
      return;
    if (event.key !== "j" && event.key !== "k") return;
    event.preventDefault();
    move(event.key === "j" ? 1 : -1);
  }
  return (
    <section className="version-review" aria-label={t("versionChanges")}>
      <p className="version-compared-pair">
        <span>{t("vpComparedPair")}</span>
        <code>{pair.before}</code> → <code>{pair.after}</code>
      </p>
      <label className="version-review-filter">
        <input
          type="checkbox"
          onKeyDown={shortcut}
          data-changes-only
          checked={changesOnly}
          onChange={(e) => {
            setChangesOnly(e.target.checked);
            if (
              e.target.checked &&
              (page.category === "unchanged" || !diff?.counts[page.category])
            )
              changePage({
                category:
                  categories.find(
                    (c) => c !== "unchanged" && diff?.counts[c],
                  ) ?? "added",
                offset: 0,
              });
          }}
        />
        {t("vrChangesOnly")}
      </label>
      <div
        className="version-categories"
        role="group"
        aria-label={t("versionChanges")}
      >
        {categories
          .filter((c) => !changesOnly || c !== "unchanged")
          .map((c) => (
            <button
              key={c}
              type="button"
              className="button subtle"
              data-category={c}
              onKeyDown={shortcut}
              aria-pressed={page.category === c}
              onClick={() => {
                if (c !== page.category) changePage({ category: c, offset: 0 });
              }}
            >
              {t(categoryLabel[c])} · {diff?.counts[c] ?? "…"}
            </button>
          ))}
      </div>
      <ResourceState {...resource} onRetry={resource.reload} />
      {diff && (
        <>
          <VersionSummary
            before={diff.before_summary}
            after={diff.after_summary}
          />
          <div className="version-review-tools">
            <button
              type="button"
              className="button subtle"
              onKeyDown={shortcut}
              aria-keyshortcuts="k"
              disabled={target(-1) === undefined}
              onClick={() => {
                move(-1);
              }}
            >
              {t("vrPrev")}
            </button>
            <button
              type="button"
              className="button subtle"
              onKeyDown={shortcut}
              aria-keyshortcuts="j"
              disabled={target(1) === undefined}
              onClick={() => {
                move(1);
              }}
            >
              {t("vrNext")}
            </button>
          </div>
          <DiffTable
            diff={diff}
            page={page}
            activeId={activeId}
            table={table}
            onFocus={setActiveId}
            onKeyDown={shortcut}
            onOpen={(file, trigger) => {
              restore.current = rememberPosition(trigger);
              setActiveId(file.file_id);
              setOpened(file);
            }}
          />
          {!diff.files.length && <p>{t("versionNoChanges")}</p>}
          <div className="version-controls">
            <button
              className="button subtle"
              type="button"
              disabled={page.offset === 0}
              onClick={() => {
                changePage({
                  ...page,
                  offset: Math.max(0, page.offset - pageSize),
                });
              }}
            >
              {t("previous")}
            </button>
            <span>{t("versionOffset", { offset: page.offset + 1 })}</span>
            <button
              className="button subtle"
              type="button"
              disabled={diff.next_offset == null}
              onClick={() => {
                if (diff.next_offset != null)
                  changePage({ ...page, offset: diff.next_offset });
              }}
            >
              {t("next")}
            </button>
          </div>
          {onCandidate && (
            <ReviewEntry
              datasetId={datasetId}
              pair={pair}
              onCandidate={onCandidate}
            />
          )}
          {opened && (
            <FileReview
              item={opened}
              pair={pair}
              datasetId={datasetId}
              versions={versions}
              report={report}
              onReportChange={setReport}
              onBack={() => {
                setOpened(null);
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
