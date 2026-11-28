import { post } from "../../api/client";

import type {
  ChunkPreview,
  RenderedSpan,
  SearchPreview,
} from "./GroundingLabSchemas";

export type GroundingMode = "span" | "search" | "chunk";
export interface GroundingDraft {
  source: string;
  options: string;
}

export type GroundingResult =
  | { mode: "span"; source: string; span: RenderedSpan }
  | { mode: "search"; hits: SearchPreview["hits"] }
  | { mode: "chunk"; located: boolean; preview: ChunkPreview };

function isOptionsObject(input: unknown): input is Record<string, unknown> {
  return typeof input === "object" && input !== null && !Array.isArray(input);
}

export function parseGroundingOptions(options: string) {
  const params: unknown = JSON.parse(options);
  if (!isOptionsObject(params)) throw new SyntaxError();
  return params;
}

export async function runGrounding(
  mode: GroundingMode,
  { source, options }: GroundingDraft,
): Promise<GroundingResult> {
  const params = parseGroundingOptions(options);
  if (mode === "span") {
    const span = await post<RenderedSpan>("/api/kg/grounding/verify-span", {
      ...params,
      source_text: source,
    });
    return { mode, source, span };
  }
  if (mode === "search") {
    const { max_candidates, max_neighbors, ...graph } = params;
    const { hits } = await post<SearchPreview>(
      "/api/kg/grounding/hybrid-search",
      {
        ...graph,
        query: { text: source, max_candidates, max_neighbors },
      },
    );
    return { mode, hits };
  }
  const preview = await post<ChunkPreview>(
    "/api/datasheets/interchange/chunk-preview",
    {
      ...params,
      document: source,
    },
  );
  return { mode, preview, located: params.span != null };
}
