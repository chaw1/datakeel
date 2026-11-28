import { useLayoutEffect, useMemo, useRef, useState } from "react";

import { useI18n } from "../../../i18n/useI18n";

import { EpisodeTimeline } from "./EpisodeTimeline";
import { readWitnessFile, scopeWitnesses, WitnessError } from "./witness";
import "./episode.css";

import type { WitnessReport } from "./witness";
import type { Version } from "../../../api/types";

interface Props {
  datasetId: string;
  assetId: string;
  versions: readonly Version[];
  report: WitnessReport | null;
  onReportChange: (report: WitnessReport | null) => void;
}

type ErrorLabel = "erMismatch" | "erLimit" | "erInvalid";

function errorLabel(error: unknown): ErrorLabel {
  if (error instanceof WitnessError) {
    if (error.code === "mismatch") return "erMismatch";
    if (error.code === "limit") return "erLimit";
  }
  return "erInvalid";
}

export default function EpisodeEvidence({
  datasetId,
  assetId,
  versions,
  report,
  onReportChange,
}: Props) {
  const { t } = useI18n();
  const request = useRef(0);
  const picker = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<ErrorLabel | null>(null);
  const [loading, setLoading] = useState(false);
  const versionKey = JSON.stringify(versions.map(({ id }) => id));
  useLayoutEffect(
    () => () => {
      request.current++;
    },
    [datasetId, assetId, versionKey],
  );

  const scoped = useMemo(() => {
    try {
      return {
        events: report
          ? scopeWitnesses(report, datasetId, versions, assetId)
          : [],
        error: null,
      };
    } catch (reason) {
      return { events: [], error: errorLabel(reason) };
    }
  }, [report, datasetId, versions, assetId]);
  async function open(file: File | undefined) {
    if (!file) return;
    const current = ++request.current;
    setError(null);
    onReportChange(null);
    setLoading(true);
    try {
      const parsed = await readWitnessFile(file);
      if (request.current === current) onReportChange(parsed);
    } catch (reason) {
      if (request.current === current) setError(errorLabel(reason));
    } finally {
      if (request.current === current) setLoading(false);
    }
  }
  const problem = error ?? scoped.error;
  return (
    <section className="episode-evidence" aria-label={t("erTitle")}>
      <h4>{t("erTitle")}</h4>
      <p className="muted">{t("erHint")}</p>
      <div className="episode-file-controls">
        <label className="button subtle episode-picker">
          {t("erInput")}
          <input
            ref={picker}
            type="file"
            accept=".json,application/json"
            data-episode-input=""
            onChange={(event) => {
              const file = event.currentTarget.files?.[0];
              event.currentTarget.value = "";
              void open(file);
            }}
          />
        </label>
        {(report || loading || error) && (
          <button
            type="button"
            className="text-button"
            onClick={() => {
              picker.current?.focus({ preventScroll: true });
              request.current++;
              onReportChange(null);
              setError(null);
              setLoading(false);
            }}
          >
            {t("erClear")}
          </button>
        )}
      </div>
      {loading && <p role="status">{t("loadingData")}</p>}
      {problem && (
        <p data-episode-error="" role="alert" className="error-banner">
          {t(problem)}
        </p>
      )}
      {report && !problem && (
        <>
          <p className="episode-provenance">
            <strong>{t("erUnverified")}</strong>
            <span>
              {t("erCount", {
                count: scoped.events.length,
                version: report.source_version,
              })}
            </span>
          </p>
          {!report.complete && <p>{t("erPartial")}</p>}
          {scoped.events.length ? (
            <EpisodeTimeline
              events={scoped.events}
              datasetId={datasetId}
              version={report.source_version}
            />
          ) : (
            <p>{t("erEmpty")}</p>
          )}
        </>
      )}
    </section>
  );
}
