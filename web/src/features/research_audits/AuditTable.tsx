import { useState } from "react";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import type { ReactNode } from "react";

const pageSize = 20;

export function AuditTable<T>({
  title,
  columns,
  rows,
  cells,
  empty,
}: {
  title: string;
  columns: string[];
  rows: readonly T[];
  cells: (row: T) => ReactNode[];
  empty?: string;
}) {
  const { t } = useI18n();
  const [page, setPage] = useState(0);
  const offset = Math.min(
    page * pageSize,
    Math.max(0, Math.floor((rows.length - 1) / pageSize)) * pageSize,
  );
  const visible = rows.slice(offset, offset + pageSize);
  return (
    <div className="research-audits-table">
      <div className="table-scroll">
        <table>
          <caption>{title}</caption>
          <thead>
            <tr>
              {columns.map((column, index) => (
                <th key={index} scope="col">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, i) => (
              <tr key={offset + i}>
                {cells(row).map((cell, index) => (
                  <td key={index}>{cell}</td>
                ))}
              </tr>
            ))}
            {!visible.length && (
              <tr>
                <td colSpan={columns.length}>{empty ?? t("auditNoRows")}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {rows.length > pageSize && (
        <div className="research-audits-pagination">
          <Button
            size="sm"
            disabled={!offset}
            onClick={() => {
              setPage(page - 1);
            }}
          >
            {t("auditPrevious")}
          </Button>
          <span>
            {t("auditPage", {
              start: offset + 1,
              end: offset + visible.length,
              count: rows.length,
            })}
          </span>
          <Button
            size="sm"
            disabled={offset + visible.length >= rows.length}
            onClick={() => {
              setPage(page + 1);
            }}
          >
            {t("auditNext")}
          </Button>
        </div>
      )}
    </div>
  );
}
