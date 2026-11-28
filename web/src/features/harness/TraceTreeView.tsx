import { useMemo, useState } from "react";

import { Icon } from "../../components/Icon";
import { ResourceState } from "../../components/ResourceState";
import { Badge, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useResource } from "../../lib/useResource";

import { traceTreePath } from "./governanceInsightsApi";
import "./TraceTreeView.css";

import type { TraceTree, TraceTreeSpan } from "./governanceInsightsApi";
import type { IconName } from "../../components/Icon";
import type { Locale, Translate } from "../../i18n/context";
import type { MessageKey } from "../../i18n/en";

const kinds = {
  root: ["govTreeRoot", "workflow"],
  agent: ["govTreeAgent", "agent"],
  tool: ["govTreeTool", "operator"],
  model: ["govTreeModel", "message"],
} as const satisfies Record<TraceTreeSpan["kind"], [MessageKey, IconName]>;
const statuses = {
  observed: ["govTreeObserved", "neutral"],
  ok: ["govTreeOk", "ok"],
  error: ["govTreeError", "danger"],
  incomplete: ["govTreeIncomplete", "warn"],
} as const;

function spanName(span: TraceTreeSpan, t: Translate) {
  return span.kind === "root" ? t("govTreeRoot") : span.name;
}

function duration(span: TraceTreeSpan, locale: Locale) {
  return span.duration_ms.toLocaleString(locale, { maximumFractionDigits: 3 });
}

function billedCost(nanos: string, locale: Locale) {
  // Keep sub-cent charges exact, including settlements beyond Number.MAX_SAFE_INTEGER.
  const amount = BigInt(nanos);
  const fraction = String(amount % 1_000_000_000n).padStart(9, "0");
  return new Intl.NumberFormat(locale, { style: "currency", currency: "USD" })
    .formatToParts(amount / 1_000_000_000n)
    .map((part) =>
      part.type === "fraction" ? fraction.replace(/0{1,3}$/, "") : part.value,
    )
    .join("");
}

function SpanBrowser({ spans }: { spans: TraceTreeSpan[] }) {
  const { t, locale } = useI18n();
  const [selection, setSelection] = useState("");
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const { nodes, children } = useMemo(() => {
    const nodes = new Map(spans.map((span) => [span.id, span]));
    const children = new Map<string | null, TraceTreeSpan[]>();
    for (const span of spans) {
      const siblings = children.get(span.parent_id);
      if (siblings) siblings.push(span);
      else children.set(span.parent_id, [span]);
    }
    return { nodes, children };
  }, [spans]);
  const roots = children.get(null) ?? [];
  const selected = nodes.get(selection) ?? roots.at(0);
  if (!selected) return null;
  const selectedId = selected.id;

  function toggle(span: TraceTreeSpan) {
    const next = new Set(collapsed);
    if (next.has(span.id)) next.delete(span.id);
    else next.add(span.id);
    setCollapsed(next);
    setSelection(span.id);
  }
  function followLink(target: TraceTreeSpan) {
    const next = new Set(collapsed);
    let parent = target.parent_id;
    while (parent !== null) {
      next.delete(parent);
      parent = nodes.get(parent)?.parent_id ?? null;
    }
    setCollapsed(next);
    setSelection(target.id);
  }
  function branch(span: TraceTreeSpan, runMs: number) {
    const descendants = children.get(span.id);
    const open = !collapsed.has(span.id);
    const name = spanName(span, t);
    const [status, tone] = statuses[span.status];
    return (
      <li key={span.id}>
        <div className="trace-tree-row" data-selected={selectedId === span.id}>
          {descendants ? (
            <button
              className="trace-tree-toggle"
              type="button"
              aria-expanded={open}
              aria-label={t("govTreeBranch", { name })}
              onClick={() => {
                toggle(span);
              }}
            >
              <Icon name="chevron" size={14} />
            </button>
          ) : (
            <span className="trace-tree-leaf" aria-hidden="true">
              ·
            </span>
          )}
          <button
            type="button"
            className="trace-tree-node"
            aria-pressed={selectedId === span.id}
            onClick={() => {
              setSelection(span.id);
            }}
          >
            <Icon name={kinds[span.kind][1]} size={16} />
            <span className="trace-tree-name">
              {span.kind !== "root" && <small>{t(kinds[span.kind][0])}</small>}
              <strong title={name}>{name}</strong>
            </span>
            <span className="trace-tree-badges">
              <Badge tone={tone} dot>
                {t(status)}
              </Badge>
              {span.kind === "model" && span.billing && (
                <Badge
                  tone={span.billing.status === "unknown" ? "warn" : "neutral"}
                >
                  {t(
                    span.billing.status === "unknown"
                      ? "govTreeUnknown"
                      : "govTreeActual",
                    {
                      cost: billedCost(span.billing.cost_nanos, locale),
                    },
                  )}
                </Badge>
              )}
            </span>
            <span
              className="trace-tree-duration"
              title={t("govTreeDurationHint")}
            >
              {duration(span, locale)} {t("milliseconds")}
              <span aria-hidden="true">
                <i
                  style={{
                    width: `${String(runMs ? Math.min(100, (span.duration_ms / runMs) * 100) : 0)}%`,
                  }}
                />
              </span>
            </span>
          </button>
        </div>
        {descendants && open && (
          <ul>{descendants.map((child) => branch(child, runMs))}</ul>
        )}
      </li>
    );
  }

  return (
    <div className="trace-tree-browser">
      <ul className="trace-tree-roots">
        {roots.map((root) => branch(root, root.duration_ms))}
      </ul>
      <aside aria-label={t("govTreeDetails")} className="trace-tree-inspector">
        <h3>{t("govTreeDetails")}</h3>
        <strong>{spanName(selected, t)}</strong>
        {selected.kind === "model" && selected.billing && (
          <p>
            {t("govTreeTokens", {
              count: selected.billing.accounted_tokens.toLocaleString(locale),
            })}
          </p>
        )}
        <dl>
          <dt>{t("govTreeDuration")}</dt>
          <dd>
            {duration(selected, locale)} {t("milliseconds")}
          </dd>
          <dt>{t("govTreeSpanId")}</dt>
          <dd>
            <code>{selected.id}</code>
          </dd>
          <dt>{t("govTreeCorrelation")}</dt>
          <dd>
            <code>{selected.correlation_id}</code>
          </dd>
          {selected.links.length > 0 && (
            <>
              <dt>{t("govTreeLinks")}</dt>
              {selected.links.map((id) => {
                const target = nodes.get(id);
                return (
                  <dd key={id}>
                    {target ? (
                      <button
                        type="button"
                        className="trace-tree-link"
                        onClick={() => {
                          followLink(target);
                        }}
                      >
                        {spanName(target, t)} <code>{id}</code>
                      </button>
                    ) : (
                      <code>{id}</code>
                    )}
                  </dd>
                );
              })}
            </>
          )}
          {selected.events && selected.events.length > 0 && (
            <>
              <dt>{t("govTreeEvents")}</dt>
              {selected.events.map((event) => (
                <dd key={event.correlation_id}>
                  {t(
                    event.name === "datakeel.tool.started"
                      ? "govTreeToolStarted"
                      : "govTreeAudit",
                  )}{" "}
                  · {event.label}
                  <code>{event.correlation_id}</code>
                </dd>
              ))}
            </>
          )}
        </dl>
      </aside>
    </div>
  );
}

export function TraceTreeView({ conversationId }: { conversationId: string }) {
  const { t } = useI18n();
  const resource = useResource<TraceTree>(
    conversationId ? traceTreePath(conversationId) : null,
  );
  const spans = resource.value?.spans;
  return (
    <Surface
      as="section"
      className="trace-tree-panel"
      aria-label={t("govTreeTitle")}
    >
      <div className="card-heading">
        <h2>{t("govTreeTitle")}</h2>
        <div>
          {spans && <span>{t("govTreeCount", { count: spans.length })}</span>}
          <Badge tone="accent">
            <Icon name="quality" size={13} />
            {t("govTreeRedacted")}
          </Badge>
        </div>
      </div>
      <ResourceState {...resource} onRetry={resource.reload} />
      {!conversationId ? (
        <p className="trace-tree-notice">{t("govTreeSelect")}</p>
      ) : (
        spans &&
        (spans.length ? (
          <SpanBrowser key={conversationId} spans={spans} />
        ) : (
          <p className="trace-tree-notice">{t("govTreeEmpty")}</p>
        ))
      )}
    </Surface>
  );
}
