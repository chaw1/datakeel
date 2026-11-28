import { useI18n } from "../../../i18n/useI18n";

import type { Witness, WitnessEvent } from "./witness";

const clocks = {
  capture: "erCapture",
  container: "erContainer",
  logical: "erLogical",
  unknown: "erUnknownClock",
} as const;

function Facts({ witness }: { witness: Witness }) {
  const { t } = useI18n();
  const { start_tick, end_tick } = witness;
  const fields = [
    [t("erWitness"), witness.id],
    [t("erAsset"), witness.asset_id],
    [t("erSource"), witness.source_id || "—"],
    [t("erTrack"), witness.track_id],
    [t("erClock"), t(clocks[witness.clock_kind])],
    [
      t("erRange"),
      start_tick !== null && end_tick !== null
        ? `[${start_tick}, ${end_tick})`
        : t("erTimeUnknown"),
    ],
    [t("erRate"), witness.ticks_per_second ?? "—"],
    [t("erPair"), witness.pair_id ?? "—"],
  ];
  return (
    <dl>
      {fields.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function EpisodeDetail({
  event,
  version,
}: {
  event: WitnessEvent;
  version: string;
}) {
  const { t } = useI18n();
  return (
    <section
      className="episode-detail"
      data-episode-detail={event.witness.id}
      aria-label={t("erDetails")}
    >
      <h5>
        {t("erDetails")} · <code>{version}</code>
      </h5>
      <div className="episode-detail-tracks">
        <div>
          <h6>{t("erSourceTrack")}</h6>
          <Facts witness={event.witness} />
        </div>
        <div>
          <h6>{t("erPartnerTrack")}</h6>
          {event.linked && event.partner ? (
            <Facts witness={event.partner} />
          ) : (
            <p>{t(event.witness.pair_id ? "erUnknown" : "erMissing")}</p>
          )}
        </div>
      </div>
      {event.gapBefore && <p>{t("erGap")}</p>}
    </section>
  );
}
