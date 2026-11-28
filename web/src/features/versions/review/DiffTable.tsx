import { useI18n } from "../../../i18n/useI18n";
import { bytes } from "../../../lib/format";

import { categoryLabel } from "./diff";

import type { Diff, DiffFile, Page } from "./diff";
import type { KeyboardEvent, RefObject } from "react";

export function DiffTable({
  diff,
  page,
  activeId,
  table,
  onFocus,
  onKeyDown,
  onOpen,
}: {
  diff: Diff;
  page: Page;
  activeId: string | null;
  table: RefObject<HTMLDivElement | null>;
  onKeyDown: (event: KeyboardEvent) => void;
  onFocus: (id: string) => void;
  onOpen: (file: DiffFile, trigger: HTMLButtonElement) => void;
}) {
  const { t } = useI18n();
  return (
    <div
      ref={table}
      className="table-scroll version-file-diff"
      data-category={page.category}
    >
      <table aria-rowcount={diff.counts[page.category] + 1}>
        <caption>{t(categoryLabel[page.category])}</caption>
        <thead>
          <tr aria-rowindex={1}>
            <th>{t("fileName")}</th>
            <th>{t("versionBefore")}</th>
            <th>{t("versionAfter")}</th>
          </tr>
        </thead>
        <tbody>
          {diff.files.map((item, index) => {
            const name =
              item.after?.filename ?? item.before?.filename ?? item.file_id;
            return (
              <tr
                key={item.file_id}
                aria-rowindex={page.offset + index + 2}
                data-selected={activeId === item.file_id}
              >
                <th scope="row">
                  <button
                    className="text-button"
                    type="button"
                    onKeyDown={onKeyDown}
                    data-review-file={item.file_id}
                    aria-label={t("vrInspect", { name, id: item.file_id })}
                    onFocus={() => {
                      onFocus(item.file_id);
                    }}
                    onClick={(e) => {
                      onOpen(item, e.currentTarget);
                    }}
                  >
                    {name}
                  </button>
                </th>
                {[item.before, item.after].map((file, i) => {
                  const version =
                    i === 0 ? diff.before_version : diff.after_version;
                  return (
                    <td key={version}>
                      {file ? (
                        <>
                          {bytes(file.size)}{" "}
                          <details className="version-file-hash">
                            <summary
                              aria-label={t("vpFileHash", {
                                file: file.filename,
                                version,
                              })}
                            >
                              <code>{file.sha256.slice(0, 12)}</code>
                            </summary>
                            <code>{file.sha256}</code>
                          </details>
                        </>
                      ) : (
                        t(i === 0 ? "vrAddedSide" : "vrRemovedSide")
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
