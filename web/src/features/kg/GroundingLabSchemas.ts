// Response contracts generated from the knowledge workbench OpenAPI schema.
import type { components } from "../../api/generated";

type BoundingBox = {
  left: number;
  top: number;
  right: number;
  bottom: number;
};

export type ChunkPreview = {
  projection: NormalizedDocumentProjection;
  chunks: HybridChunk[];
  geometry: ProjectedBlock[];
};

type HybridChunk = {
  source_id: string;
  adapter_version: "layout-v1";
  raw_bytes_sha256: string;
  nfc_text_sha256: string;
  adapter_sha256: string;
  text: string;
  heading_path: string[];
  block_types: ("heading" | "paragraph" | "table" | "list_item" | "code")[];
  source_spans: TextSpan[];
  page_numbers: number[];
  table_integrity: "none" | "whole" | "row_split";
  token_estimate: number;
};

type HybridSearchHit = {
  entity: components["schemas"]["KGEntity"];
  lexical_rank?: number | null;
  neighbor_rank?: number | null;
  lexical_witness?: SearchWitness | null;
  neighbor_witness?: NeighborWitness | null;
  score: number;
};

type NeighborWitness = {
  assertion_id: string;
  source: components["schemas"]["AssetRef"];
  status: "accepted";
  seed_id: string;
  predicate: string;
};

type NormalizedDocumentProjection = {
  source_id: string;
  adapter_version: "layout-v1";
  raw_bytes_sha256: string;
  nfc_text_sha256: string;
  adapter_sha256: string;
  schema_version: "1";
  pages: PageBox[];
  text: string;
  blocks: ProjectedBlock[];
};

type PageBox = {
  page_no: number;
  width: number;
  height: number;
};

type ProjectedBlock = {
  start: number;
  end: number;
  block_id: string;
  page_no: number;
  bbox: BoundingBox;
  kind: "heading" | "paragraph" | "table" | "list_item" | "code";
  level?: number | null;
  row_spans: TextSpan[];
};

export type RenderedSpan = {
  selector: SourceSpanSelector;
  quote: string;
  support: "verbatim" | "normalized" | "candidate_only";
  review_hints: (
    "head_missing" | "tail_missing" | "local_negation" | "roles_reversed"
  )[];
};

export type SearchPreview = {
  hits: HybridSearchHit[];
};

type SearchWitness = {
  assertion_id: string;
  source: components["schemas"]["AssetRef"];
  status: "candidate" | "accepted" | "rejected";
};

type SourceSpanSelector = {
  source_id: string;
  raw_bytes_sha256: string;
  nfc_text_sha256: string;
  start: number;
  end: number;
};

type TextSpan = {
  start: number;
  end: number;
};
