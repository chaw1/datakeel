import { useLayoutEffect, useRef } from "react";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { KGBadge } from "./KGBadge";

import type { KGRelation } from "../../api/kg";
import type { RefObject } from "react";

export function KGRelations({
  pageIndex,
  onPage,
  positionRef,
  busy,
  onDecide,
  relations,
  selected,
  onSelect,
  onInspect,
}: {
  pageIndex: number;
  onPage: (page: number) => void;
  positionRef: RefObject<{ top: number; left: number }>;
  busy: boolean;
  onDecide: (status: "accepted" | "rejected") => void;
  relations: KGRelation[];
  selected: string[];
  onSelect: (ids: string[]) => void;
  onInspect: (id: string) => void;
}) {
  const { t } = useI18n();
  const rows = [...relations].sort(
    (a, b) =>
      Number(b.assertion.verification === "needs_review") -
      Number(a.assertion.verification === "needs_review"),
  );

  const pageSize = 25;
  const totalPages = Math.ceil(rows.length / pageSize);
  const page = Math.max(0, Math.min(pageIndex, totalPages - 1));
  const viewport = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const table = viewport.current;
    if (!table) return;
    table.scrollTop = positionRef.current.top;
    table.scrollLeft = positionRef.current.left;
  }, [positionRef, page]);
  function move(next: number) {
    positionRef.current = { top: 0, left: 0 };
    onPage(next);
  }
  const start = page * pageSize;
  const visible = rows.slice(start, start + pageSize);
  const ids = visible.flatMap((row) =>
    row.assertion.id ? [row.assertion.id] : [],
  );
  return (
    <>
      <div className="kg-selection">
        <strong role="status">
          {t("kgSelected", { count: selected.length })}
        </strong>
        <span>
          {t("kgRelationCount", {
            count: relations.length,
          })}
        </span>
        <Button
          disabled={!selected.length || busy}
          onClick={() => {
            onDecide("accepted");
          }}
        >
          {t("kgAccept")}
        </Button>
        <Button
          variant="danger"
          disabled={!selected.length || busy}
          onClick={() => {
            onDecide("rejected");
          }}
        >
          {t("kgReject")}
        </Button>
        {totalPages > 1 && (
          <div className="kg-page-controls">
            <span role="status">
              {t("kgPageBounds", {
                start: start + 1,
                end: start + visible.length,
                total: rows.length,
              })}
            </span>
            <Button
              size="sm"
              disabled={!page}
              onClick={() => {
                move(page - 1);
              }}
            >
              {t("kgPrevious")}
            </Button>
            <Button
              size="sm"
              disabled={page + 1 >= totalPages}
              onClick={() => {
                move(page + 1);
              }}
            >
              {t("kgNext")}
            </Button>
          </div>
        )}
      </div>
      <div
        key={page}
        ref={viewport}
        className="table-scroll kg-scroll"
        onScroll={(event) => {
          positionRef.current = {
            top: event.currentTarget.scrollTop,
            left: event.currentTarget.scrollLeft,
          };
        }}
      >
        <table className="kg-relations">
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  aria-label={t("kgSelectAll")}
                  checked={
                    ids.length > 0 && ids.every((id) => selected.includes(id))
                  }
                  onChange={(event) => {
                    const rest = selected.filter((id) => !ids.includes(id));
                    onSelect(event.target.checked ? [...rest, ...ids] : rest);
                  }}
                />
              </th>
              <th>{t("kgHead")}</th>
              <th>{t("kgPredicate")}</th>
              <th>{t("kgTail")}</th>
              <th>{t("kgStatus")}</th>
              <th>{t("kgVerification")}</th>
              <th>{t("kgExtractor")}</th>
              <th>{t("kgEvidence")}</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => {
              const id = row.assertion.id ?? "";
              return (
                <tr
                  key={id}
                  data-relation-id={id}
                  data-selected={selected.includes(id) || undefined}
                  data-verification={row.assertion.verification}
                >
                  <td>
                    <input
                      type="checkbox"
                      aria-label={t("kgSelect", {
                        name: `${row.head.name} ${row.assertion.predicate} ${row.tail.name}`,
                      })}
                      checked={selected.includes(id)}
                      disabled={!id}
                      onChange={(event) => {
                        onSelect(
                          event.target.checked
                            ? [...selected, id]
                            : selected.filter((item) => item !== id),
                        );
                      }}
                    />
                  </td>
                  <td>
                    <strong>{row.head.name}</strong>
                    <small>{row.head.type}</small>
                  </td>
                  <td>
                    <code>{row.assertion.predicate.replace(/^kg\./, "")}</code>
                  </td>
                  <td>
                    <strong>{row.tail.name}</strong>
                    <small>{row.tail.type}</small>
                  </td>
                  <td>
                    <KGBadge value={row.assertion.status} />
                  </td>
                  <td>
                    <KGBadge value={row.assertion.verification} />
                  </td>
                  <td>
                    {row.extractor}
                    <small>{row.model}</small>
                  </td>
                  <td>
                    <button
                      className="text-button"
                      onClick={() => {
                        onInspect(id);
                      }}
                    >
                      {t("kgInspect")}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {!rows.length && <p className="kg-empty">{t("kgEmpty")}</p>}
      </div>
    </>
  );
}
