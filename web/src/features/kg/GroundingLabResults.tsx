import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import type { GroundingResult } from "./knowledgeLabApi";

const supportLabels = {
  verbatim: "groundLabSupportVerbatim",
  normalized: "groundLabSupportNormalized",
  candidate_only: "groundLabSupportCandidate",
} as const;
const hintLabels = {
  head_missing: "groundLabHeadMissing",
  tail_missing: "groundLabTailMissing",
  local_negation: "groundLabNegation",
  roles_reversed: "groundLabReversed",
} as const;

export function GroundingLabResults({ result }: { result: GroundingResult }) {
  const { t } = useI18n();
  if (result.mode === "span") {
    const { quote, selector, support, review_hints } = result.span;
    const chars = Array.from(result.source.normalize("NFC"));
    return (
      <section className="grounding-result" aria-label={t("groundLabRendered")}>
        <div className="grounding-meta">
          <h3>{t("groundLabRendered")}</h3>
          <Badge tone={support === "candidate_only" ? "warn" : "ok"}>
            {t(supportLabels[support])}
          </Badge>
        </div>
        <small>
          {selector.source_id} · {t("kgOffsets", selector)}
        </small>
        <blockquote>
          {chars.slice(0, selector.start).join("")}
          <mark>{quote}</mark>
          {chars.slice(selector.end).join("")}
        </blockquote>
        {review_hints.length > 0 && (
          <ul className="grounding-hints">
            {review_hints.map((hint) => (
              <li key={hint}>
                <Badge tone="warn">{t(hintLabels[hint])}</Badge>
              </li>
            ))}
          </ul>
        )}
      </section>
    );
  }
  if (result.mode === "search") {
    if (!result.hits.length)
      return <p className="grounding-help">{t("groundLabNoHits")}</p>;
    return (
      <ol
        className="grounding-result grounding-hits"
        aria-label={t("groundLabSearch")}
      >
        {result.hits.map((hit) => (
          <li key={hit.entity.asset_ref.asset_id}>
            <div className="grounding-meta">
              <strong>{hit.entity.name}</strong>
              <small>{hit.entity.type}</small>
            </div>
            <div className="grounding-score">
              <meter
                min={0}
                max={2 / 61}
                value={hit.score}
                aria-label={`${hit.entity.name} · ${t("groundLabScore")}`}
              />
              <span>
                {t("groundLabScore")} {hit.score.toFixed(6)}
              </span>
            </div>
            <small>
              {t("groundLabLexicalRank")} {hit.lexical_rank ?? "—"} ·{" "}
              {t("groundLabNeighborRank")} {hit.neighbor_rank ?? "—"}
            </small>
          </li>
        ))}
      </ol>
    );
  }
  const { projection, chunks, geometry } = result.preview;
  return (
    <section className="grounding-result" aria-label={t("groundLabChunk")}>
      <dl className="grounding-digests">
        <dt>{t("groundLabRawHash")}</dt>
        <dd>{projection.raw_bytes_sha256}</dd>
        <dt>{t("groundLabNFCHash")}</dt>
        <dd>{projection.nfc_text_sha256}</dd>
      </dl>
      {result.located && (
        <div className="grounding-geometry">
          <h3>{t("groundLabGeometry")}</h3>
          {geometry.length ? (
            <ul>
              {geometry.map(({ block_id, page_no, bbox, start, end }) => (
                <li key={block_id}>
                  <Badge>{t("groundLabPage", { n: page_no })}</Badge>{" "}
                  <strong>{block_id}</strong> · {t("kgOffsets", { start, end })}{" "}
                  · ({[bbox.left, bbox.top].join(", ")}) – (
                  {[bbox.right, bbox.bottom].join(", ")})
                </li>
              ))}
            </ul>
          ) : (
            <p>{t("groundLabNoGeometry")}</p>
          )}
        </div>
      )}
      <ol className="grounding-chunks">
        {chunks.map((chunk, index) => (
          <li key={chunk.source_spans[chunk.source_spans.length - 1].end}>
            <div className="grounding-meta">
              <h3>{t("groundLabChunkNumber", { n: index + 1 })}</h3>
              {chunk.page_numbers.map((n) => (
                <Badge key={n}>{t("groundLabPage", { n })}</Badge>
              ))}
              {chunk.table_integrity !== "none" && (
                <Badge tone="accent">
                  {t(
                    chunk.table_integrity === "whole"
                      ? "groundLabWhole"
                      : "groundLabSplit",
                  )}
                </Badge>
              )}
            </div>
            {chunk.heading_path.length > 0 && (
              <p className="grounding-breadcrumbs">
                {chunk.heading_path.join(" › ")}
              </p>
            )}
            <pre>{chunk.text}</pre>
          </li>
        ))}
      </ol>
    </section>
  );
}
