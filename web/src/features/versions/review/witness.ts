import { WitnessError } from "./witnessSchema";
import { compareTick, linkPair, sourceInterval } from "./witnessTime";

import type { Witness, WitnessReport } from "./witnessSchema";
import type { SourceInterval } from "./witnessTime";
import type { Version } from "../../../api/types";

export { readWitnessFile, WitnessError } from "./witnessSchema";
export type { Witness, WitnessReport } from "./witnessSchema";

export interface WitnessEvent {
  witness: Witness;
  partner: Witness | null;
  linked: boolean;
  gapBefore: boolean;
}

interface TimedEvent extends WitnessEvent {
  time: SourceInterval | null;
}

function chronological(events: TimedEvent[]): WitnessEvent[] {
  const groups = new Map<string, TimedEvent[]>();
  const withoutClock: TimedEvent[] = [];
  for (const event of events) {
    if (!event.time) {
      withoutClock.push(event);
      continue;
    }
    const group = groups.get(event.time.source) ?? [];
    group.push(event);
    groups.set(event.time.source, group);
  }
  const ordered: TimedEvent[] = [];
  for (const group of groups.values()) {
    group.sort((a, b) =>
      a.time && b.time
        ? compareTick(a.time.start, a.time.scale, b.time.start, b.time.scale)
        : 0,
    );
    const latest = new Map<string, SourceInterval>();
    for (const event of group) {
      const time = event.time;
      if (!time) continue;
      const track = JSON.stringify([
        event.witness.asset_id,
        event.witness.track_id,
      ]);
      const previous = latest.get(track);
      event.gapBefore =
        !!previous &&
        compareTick(time.start, time.scale, previous.end, previous.scale) > 0;
      if (
        !previous ||
        compareTick(time.end, time.scale, previous.end, previous.scale) > 0
      ) {
        latest.set(track, time);
      }
      ordered.push(event);
    }
  }
  return ordered.concat(withoutClock);
}

export function scopeWitnesses(
  report: WitnessReport,
  datasetId: string,
  versions: readonly Version[],
  selectedAssetId: string,
): WitnessEvent[] {
  const version = versions.find((item) => item.id === report.source_version);
  if (report.dataset_id !== datasetId || !version)
    throw new WitnessError("mismatch");
  const manifest = new Map(version.manifest.map((file) => [file.id, file]));
  if (
    !manifest.has(selectedAssetId) ||
    !report.witnesses.some((row) => row.asset_id === selectedAssetId) ||
    report.witnesses.some((row) => !manifest.has(row.asset_id))
  )
    throw new WitnessError("mismatch");

  const selectedPairs = new Set<string>();
  const pairs = new Map<string, TimedEvent>();
  const events: TimedEvent[] = [];
  for (const witness of report.witnesses) {
    const asset = manifest.get(witness.asset_id);
    if (!asset) throw new WitnessError("mismatch");
    const time = sourceInterval(witness, asset, manifest);
    const event: TimedEvent = {
      witness,
      partner: null,
      linked: false,
      gapBefore: false,
      time,
    };
    events.push(event);
    if (witness.pair_id === null) continue;
    if (witness.asset_id === selectedAssetId)
      selectedPairs.add(witness.pair_id);
    const previous = pairs.get(witness.pair_id);
    if (!previous) pairs.set(witness.pair_id, event);
    else if (linkPair(witness, previous.witness, time, previous.time)) {
      previous.partner = witness;
      event.partner = previous.witness;
      previous.linked = event.linked = true;
    }
  }
  return chronological(
    events.filter(
      ({ witness }) =>
        witness.asset_id === selectedAssetId ||
        (witness.pair_id !== null && selectedPairs.has(witness.pair_id)),
    ),
  );
}
