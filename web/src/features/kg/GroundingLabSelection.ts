import { parseGroundingOptions } from "./knowledgeLabApi";

import type { GroundingDraft } from "./knowledgeLabApi";

async function sha256(text: string) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(text),
  );
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

function splitsScalar(text: string, boundary: number) {
  const unit = text.charCodeAt(boundary);
  return unit >= 0xdc00 && unit <= 0xdfff;
}

export async function pinSelection(
  { source, options }: GroundingDraft,
  anchor: number,
  focus: number,
) {
  const params = parseGroundingOptions(options);
  if (typeof params.source_id !== "string" || !params.source_id.trim())
    throw new TypeError("source_id");
  const [from, to] = anchor === focus ? [0, source.length] : [anchor, focus];
  const prefix = source.slice(0, from).normalize("NFC");
  const selected = source.slice(from, to).normalize("NFC");
  const suffix = source.slice(to).normalize("NFC");
  const normalized = source.normalize("NFC");
  if (
    !selected ||
    splitsScalar(source, from) ||
    splitsScalar(source, to) ||
    prefix + selected + suffix !== normalized
  )
    throw new RangeError();
  const [raw_bytes_sha256, nfc_text_sha256] = await Promise.all([
    sha256(source),
    sha256(normalized),
  ]);
  const start = Array.from(prefix).length;
  const selector = {
    source_id: params.source_id,
    raw_bytes_sha256,
    nfc_text_sha256,
    start,
    end: start + Array.from(selected).length,
  };
  return JSON.stringify({ ...params, selector }, null, 2);
}
