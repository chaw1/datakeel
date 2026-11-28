import type { components } from "../../../api/generated";
import type { MessageKey } from "../../../i18n/en";

export type Diff = components["schemas"]["VersionDiff"];
export type DiffFile = Diff["files"][number];
export type Category = DiffFile["category"];
export type Pair = { before: string; after: string };
export type Page = { category: Category; offset: number };
export const pageSize = 50;
export const categories: Category[] = [
  "added",
  "removed",
  "content_changed",
  "metadata_changed",
  "unchanged",
];
export const categoryLabel: Record<Category, MessageKey> = {
  added: "versionAdded",
  removed: "versionRemoved",
  content_changed: "versionContentChanged",
  metadata_changed: "versionMetadataChanged",
  unchanged: "versionUnchanged",
};

export function matchesPage(
  value: Diff,
  dataset: string,
  pair: Pair,
  page: Page,
): boolean {
  if (
    value.dataset_id !== dataset ||
    value.before_version !== pair.before ||
    value.after_version !== pair.after ||
    value.files.length > pageSize ||
    new Set(value.files.map((f) => f.file_id)).size !== value.files.length
  )
    return false;
  return value.files.every(
    (f) =>
      f.category === page.category &&
      (f.category === "added"
        ? f.before == null
        : f.before?.id === f.file_id &&
          f.before.source_version === pair.before) &&
      (f.category === "removed"
        ? f.after == null
        : f.after?.id === f.file_id && f.after.source_version === pair.after),
  );
}

export function adjacentPage(
  diff: Diff,
  page: Page,
  direction: number,
): Page | undefined {
  if (page.category !== "unchanged") {
    if (direction > 0 && diff.next_offset != null)
      return { ...page, offset: diff.next_offset };
    if (direction < 0 && page.offset > 0)
      return { ...page, offset: Math.max(0, page.offset - pageSize) };
  }
  const changes = categories.filter(
    (c) => c !== "unchanged" && diff.counts[c] > 0,
  );
  const start = categories.indexOf(page.category);
  const category = (direction > 0 ? changes : changes.reverse()).find(
    (c) =>
      page.category === "unchanged" ||
      (categories.indexOf(c) - start) * direction > 0,
  );
  if (category)
    return {
      category,
      offset:
        direction > 0
          ? 0
          : Math.floor((diff.counts[category] - 1) / pageSize) * pageSize,
    };
}
