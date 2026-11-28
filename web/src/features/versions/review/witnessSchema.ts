export const MAX_WITNESS_BYTES = 2 * 1024 * 1024;
const MAX_WITNESSES = 10_000;

export class WitnessError extends Error {
  constructor(readonly code: "invalid" | "limit" | "mismatch") {
    super(code);
  }
}

const clocks = ["capture", "container", "logical", "unknown"] as const;
const statuses = ["overlap", "adjacent", "unknown"] as const;

export interface Witness {
  readonly id: string;
  readonly pair_id: string | null;
  readonly asset_id: string;
  readonly source_id: string;
  readonly track_id: string;
  readonly clock_kind: (typeof clocks)[number];
  readonly start_tick: string | null;
  readonly end_tick: string | null;
  readonly ticks_per_second: string | null;
  readonly status: (typeof statuses)[number];
}

export interface WitnessReport {
  readonly schema_version: "episode-witness-v1";
  readonly dataset_id: string;
  readonly source_version: string;
  readonly witnesses: readonly Witness[];
  readonly complete: boolean;
}

function invalid(): never {
  throw new WitnessError("invalid");
}

function record(
  value: unknown,
  keys: readonly string[],
): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value))
    return invalid();
  if (
    Object.keys(value).length !== keys.length ||
    !keys.every((key) => Object.hasOwn(value, key))
  ) {
    return invalid();
  }
  return value as Record<string, unknown>;
}

// These are opaque local identities, never markup, navigation targets, or file paths to open.
function identity(value: unknown): string {
  if (typeof value !== "string" || !value.trim() || value.length > 1024)
    return invalid();
  if (
    /[<>\\]|\/\/|(?:^|\s)(?:www\.|(?:https?|javascript|data|file|ftp|mailto|blob):)/iu.test(
      value,
    )
  )
    return invalid();
  for (const char of value) {
    if (char.charCodeAt(0) < 32 || char.charCodeAt(0) === 127) return invalid();
  }
  return value;
}

function optionalIdentity(value: unknown): string | null {
  return value === null ? null : identity(value);
}

function choice<T extends string>(value: unknown, options: readonly T[]): T {
  return options.find((option) => option === value) ?? invalid();
}

function decimal(value: unknown, denominator = false): string | null {
  if (value === null) return null;
  const pattern = denominator ? /^[1-9][0-9]*$/u : /^(?:0|-?[1-9][0-9]*)$/u;
  if (
    typeof value !== "string" ||
    value.length > (denominator ? 80 : 81) ||
    !pattern.test(value)
  ) {
    return invalid();
  }
  return value;
}

const witnessKeys = [
  "id",
  "pair_id",
  "asset_id",
  "source_id",
  "track_id",
  "clock_kind",
  "start_tick",
  "end_tick",
  "ticks_per_second",
  "status",
] as const;

function readWitness(value: unknown): Witness {
  const obj = record(value, witnessKeys);
  const witness = {
    id: identity(obj.id),
    pair_id: optionalIdentity(obj.pair_id),
    asset_id: identity(obj.asset_id),
    source_id: optionalIdentity(obj.source_id) ?? "",
    track_id: identity(obj.track_id),
    clock_kind: choice(obj.clock_kind, clocks),
    status: choice(obj.status, statuses),
    start_tick: decimal(obj.start_tick),
    end_tick: decimal(obj.end_tick),
    ticks_per_second: decimal(obj.ticks_per_second, true),
  };
  const { start_tick, end_tick, ticks_per_second, status } = witness;
  if (status === "unknown") {
    if (
      witness.pair_id !== null ||
      start_tick !== null ||
      end_tick !== null ||
      ticks_per_second !== null
    )
      return invalid();
  } else if (
    !witness.pair_id ||
    !witness.source_id ||
    (witness.clock_kind !== "container" && witness.clock_kind !== "capture") ||
    start_tick === null ||
    end_tick === null ||
    ticks_per_second === null ||
    BigInt(start_tick) > BigInt(end_tick) ||
    (start_tick === end_tick && status !== "adjacent")
  ) {
    return invalid();
  }
  return witness;
}

function parseReport(value: unknown): WitnessReport {
  const obj = record(value, [
    "schema_version",
    "dataset_id",
    "source_version",
    "complete",
    "witnesses",
  ]);
  if (
    obj.schema_version !== "episode-witness-v1" ||
    typeof obj.complete !== "boolean" ||
    !Array.isArray(obj.witnesses)
  )
    return invalid();
  if (obj.witnesses.length > MAX_WITNESSES) throw new WitnessError("limit");
  const seen = new Set<string>();
  const pairs = new Map<string, Witness[]>();
  const witnesses = (obj.witnesses as unknown[]).map(readWitness);
  for (const witness of witnesses) {
    if (seen.has(witness.id)) return invalid();
    seen.add(witness.id);
    if (witness.pair_id === null) continue;
    const pair = pairs.get(witness.pair_id) ?? [];
    const first = pair.at(0);
    if (
      pair.length >= 2 ||
      (first &&
        (first.status !== witness.status ||
          (first.start_tick === first.end_tick) !==
            (witness.start_tick === witness.end_tick)))
    )
      return invalid();
    pair.push(witness);
    pairs.set(witness.pair_id, pair);
  }
  if ([...pairs.values()].some((pair) => pair.length !== 2)) return invalid();
  return {
    schema_version: obj.schema_version,
    dataset_id: identity(obj.dataset_id),
    source_version: identity(obj.source_version),
    witnesses,
    complete: obj.complete,
  };
}

export async function readWitnessFile(file: File): Promise<WitnessReport> {
  if (file.size > MAX_WITNESS_BYTES) throw new WitnessError("limit");
  const buffer = await new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reader.onabort = () => {
      reject(new WitnessError("invalid"));
    };
    reader.onload = () => {
      if (reader.result === null || typeof reader.result === "string")
        reject(new WitnessError("invalid"));
      else resolve(reader.result);
    };
    reader.readAsArrayBuffer(file);
  });
  try {
    const text = new TextDecoder("utf-8", { fatal: true }).decode(buffer);
    return parseReport(JSON.parse(text) as unknown);
  } catch (error) {
    if (error instanceof WitnessError) throw error;
    throw new WitnessError("invalid");
  }
}
