import { WitnessError } from "./witnessSchema";

import type { Witness } from "./witnessSchema";
import type { FileItem } from "../../../api/types";

export interface SourceInterval {
  source: string;
  start: bigint;
  end: bigint;
  scale: bigint;
}

function milliseconds(value: number): bigint {
  if (!Number.isSafeInteger(value) || value < 0)
    throw new WitnessError("invalid");
  return BigInt(value);
}

// The report can name a clock but cannot supply the provenance mapping.
// Container-local ticks refer to the named container. A frozen derived clip can
// additionally prove a translation onto its original, version-authorized source.
export function sourceInterval(
  witness: Witness,
  asset: FileItem,
  manifest: ReadonlyMap<string, FileItem>,
): SourceInterval | null {
  if (
    witness.clock_kind !== "container" ||
    !witness.start_tick ||
    !witness.end_tick ||
    !witness.ticks_per_second
  )
    return null;
  const media = asset.media;
  if (!media && asset.modality !== "audio" && asset.modality !== "video")
    return null;
  const parent = media?.source_asset_id ?? media?.source_file_id ?? asset.id;
  const local = witness.source_id === asset.id;
  const hasParent = parent !== asset.id && manifest.has(parent);
  if (!local && (!hasParent || witness.source_id !== parent)) return null;

  const rate = BigInt(witness.ticks_per_second);
  const start = BigInt(witness.start_tick) * 1000n;
  const end = BigInt(witness.end_tick) * 1000n;
  const origin = milliseconds(media?.source_start_ms ?? 0) * rate;
  const localStart = local ? start : start - origin;
  const localEnd = local ? end : end - origin;
  if (
    localStart < 0n ||
    (media && localEnd > milliseconds(media.probe.duration_ms) * rate)
  ) {
    throw new WitnessError("invalid");
  }
  if (
    media?.source_end_ms != null &&
    localEnd + origin > milliseconds(media.source_end_ms) * rate
  ) {
    throw new WitnessError("invalid");
  }

  const source = hasParent ? parent : asset.id;
  const offset = local && hasParent ? origin : 0n;
  const duration = manifest.get(source)?.media?.probe.duration_ms;
  if (duration != null && end + offset > milliseconds(duration) * rate) {
    throw new WitnessError("invalid");
  }
  return {
    source,
    start: start + offset,
    end: end + offset,
    scale: rate * 1000n,
  };
}

export function compareTick(
  left: bigint,
  leftScale: bigint,
  right: bigint,
  rightScale: bigint,
): number {
  const delta = left * rightScale - right * leftScale;
  return delta < 0n ? -1 : delta > 0n ? 1 : 0;
}

export function linkPair(
  witness: Witness,
  other: Witness,
  first: SourceInterval | null,
  second: SourceInterval | null,
): boolean {
  if (!first || !second || first.source !== second.source) return false;
  const left = compareTick(first.end, first.scale, second.start, second.scale);
  const right = compareTick(second.end, second.scale, first.start, first.scale);
  if (left < 0 || right < 0) throw new WitnessError("invalid");
  const relation = left === 0 || right === 0 ? "adjacent" : "overlap";
  if (relation !== witness.status) throw new WitnessError("invalid");
  // Identical source measurements from two episodes can lose their episode IDs
  // in the v1 projection. Preserve both rows without inventing a second track.
  return (
    witness.asset_id !== other.asset_id ||
    witness.track_id !== other.track_id ||
    compareTick(first.start, first.scale, second.start, second.scale) !== 0 ||
    compareTick(first.end, first.scale, second.end, second.scale) !== 0
  );
}
