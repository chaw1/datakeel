import { useId, useMemo, useRef, useState } from "react";

import { useI18n } from "../../../i18n/useI18n";

import { EpisodeDetail } from "./EpisodeDetail";

import type { Witness, WitnessEvent } from "./witness";
import type { KeyboardEvent } from "react";

const rowHeight = 72;
const maxViewport = 360;
const overscan = 4;
const windowSize = Math.ceil(maxViewport / rowHeight) + 1 + overscan * 2;

function Lane({ witness }: { witness: Witness }) {
  const { t } = useI18n();
  return (
    <>
      <strong>{witness.track_id}</strong>
      <code>
        {witness.start_tick !== null && witness.end_tick !== null
          ? `[${witness.start_tick}, ${witness.end_tick}) / ${witness.ticks_per_second ?? ""}`
          : t("erTimeUnknown")}
      </code>
    </>
  );
}

export function EpisodeTimeline({
  events,
  datasetId,
  version,
}: {
  events: readonly WitnessEvent[];
  datasetId: string;
  version: string;
}) {
  const { t } = useI18n();
  const id = useId();
  const viewport = useRef<HTMLDivElement>(null);
  const [top, setTop] = useState(0);
  const [selected, setSelected] = useState(0);
  const [detail, setDetail] = useState<number | null>(null);
  const firstVisible = Math.max(
    0,
    Math.min(events.length - 1, Math.floor(top / rowHeight)),
  );
  const start = Math.max(0, firstVisible - overscan);
  const end = Math.min(events.length, start + windowSize);
  const active =
    selected >= firstVisible && selected * rowHeight < top + maxViewport
      ? selected
      : firstVisible;
  const expanded = detail === null ? undefined : events[detail];
  const positions = useMemo(
    () => new Map(events.map((event, index) => [event.witness.id, index])),
    [events],
  );
  function reveal(index: number) {
    const el = viewport.current;
    if (!el) return;
    const height = el.clientHeight || maxViewport;
    const topEdge = index * rowHeight;
    if (topEdge < el.scrollTop) el.scrollTop = topEdge;
    else if (topEdge + rowHeight > el.scrollTop + height)
      el.scrollTop = topEdge + rowHeight - height;
    setTop(el.scrollTop);
    setSelected(index);
  }
  function jump(id: string) {
    const target = positions.get(id);
    if (target === undefined) return;
    reveal(target);
    setDetail(target);
    viewport.current?.focus({ preventScroll: true });
  }
  function inspect(index: number) {
    setSelected(index);
    setDetail((current) => (current === index ? null : index));
    viewport.current?.focus({ preventScroll: true });
  }

  function move(event: KeyboardEvent<HTMLDivElement>) {
    const el = event.currentTarget;
    if (
      event.nativeEvent.isComposing ||
      event.ctrlKey ||
      event.metaKey ||
      event.altKey ||
      event.shiftKey
    )
      return;
    const height = el.clientHeight || maxViewport;
    const page = Math.max(1, Math.floor(height / rowHeight));
    const targets: Record<string, number | undefined> = {
      ArrowUp: active - 1,
      ArrowDown: active + 1,
      Home: 0,
      End: events.length - 1,
      PageUp: active - page,
      PageDown: active + page,
    };
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      inspect(active);
      return;
    }
    const current = events.at(active);
    const partner = current?.linked ? current.partner : null;
    if (event.key === "ArrowRight" && partner) {
      event.preventDefault();
      event.stopPropagation();
      jump(partner.id);
      return;
    }
    const target = targets[event.key];
    if (target === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    const next = Math.max(0, Math.min(events.length - 1, target));
    setDetail(null);
    reveal(next);
  }

  return (
    <>
      <p className="episode-help muted" id={`${id}-help`}>
        {t("erOrder")} · {t("erKeys")}
      </p>
      <div className="episode-columns" aria-hidden="true">
        <span id={`${id}-source`}>{t("erSourceTrack")}</span>
        <span id={`${id}-related`}>{t("erPartnerTrack")}</span>
      </div>
      <div
        className="episode-scroll"
        data-episode-scroll=""
        ref={viewport}
        role="grid"
        aria-label={t("erTitle")}
        aria-describedby={`${id}-help`}
        aria-rowcount={events.length}
        aria-colcount={2}
        tabIndex={0}
        aria-activedescendant={`${id}-row-${String(active)}`}
        style={{ maxHeight: maxViewport }}
        onKeyDown={move}
        onScroll={(event) => {
          setTop(event.currentTarget.scrollTop);
        }}
      >
        <div
          role="rowgroup"
          className="episode-window"
          style={{ height: events.length * rowHeight }}
        >
          {events.slice(start, end).map((event, offset) => {
            const index = start + offset;
            const { witness, partner } = event;
            return (
              <div
                role="row"
                key={JSON.stringify([
                  datasetId,
                  version,
                  witness.asset_id,
                  witness.id,
                ])}
                className="episode-event"
                data-episode-row={witness.id}
                aria-rowindex={index + 1}
                id={`${id}-row-${String(index)}`}
                aria-selected={active === index}
                style={{ height: rowHeight, top: index * rowHeight }}
              >
                <div role="gridcell" aria-describedby={`${id}-source`}>
                  <button
                    className="episode-event-open"
                    type="button"
                    tabIndex={-1}
                    aria-expanded={detail === index}
                    onClick={() => {
                      inspect(index);
                    }}
                  >
                    <span className="episode-ordinal">{index + 1}</span>
                    <span className="episode-lane">
                      <Lane witness={witness} />
                      {event.gapBefore && <small>{t("erGap")}</small>}
                    </span>
                  </button>
                </div>
                <div
                  role="gridcell"
                  aria-describedby={`${id}-related`}
                  className="episode-partner"
                >
                  {event.linked && partner ? (
                    <button
                      type="button"
                      className="episode-event-open episode-paired-open"
                      tabIndex={-1}
                      aria-label={t("erSelectPartner", { id: partner.id })}
                      onClick={() => {
                        jump(partner.id);
                      }}
                    >
                      <span className="episode-lane">
                        <Lane witness={partner} />
                        <small>
                          {t(
                            witness.status === "adjacent"
                              ? "erAdjacent"
                              : "erOverlap",
                          )}
                        </small>
                      </span>
                    </button>
                  ) : (
                    <span className="muted">
                      {t(witness.pair_id ? "erUnknown" : "erMissing")}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
      {expanded && <EpisodeDetail event={expanded} version={version} />}
    </>
  );
}
