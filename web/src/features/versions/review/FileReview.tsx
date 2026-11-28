import { lazy, Suspense, useLayoutEffect, useMemo, useRef } from "react";

import { useI18n } from "../../../i18n/useI18n";
import { bytes } from "../../../lib/format";

import { categoryLabel } from "./diff";

import type { DiffFile, Pair } from "./diff";
import type { WitnessReport } from "./witness";
import type { Version } from "../../../api/types";

const EpisodeEvidence = lazy(() => import("./EpisodeEvidence"));

export function FileReview({
  item,
  pair,
  datasetId,
  versions,
  report,
  onReportChange,
  onBack,
}: {
  item: DiffFile;
  pair: Pair;
  datasetId: string;
  versions: Version[];
  report: WitnessReport | null;
  onReportChange: (report: WitnessReport | null) => void;
  onBack: () => void;
}) {
  const { t } = useI18n();
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (typeof element.showModal === "function") {
      element.showModal();
      return () => {
        element.close();
      };
    }
    element.setAttribute("open", "");
  }, []);
  const sides = [item.before, item.after];
  const pins = [pair.before, pair.after];
  const authorized = useMemo(
    () =>
      versions.filter(
        (version) =>
          (version.id === pair.before &&
            item.before?.id === item.file_id &&
            item.before.source_version === pair.before) ||
          (version.id === pair.after &&
            item.after?.id === item.file_id &&
            item.after.source_version === pair.after),
      ),
    [versions, pair, item],
  );
  return (
    <dialog
      ref={dialog}
      className="version-review-dialog"
      aria-labelledby="version-review-file-title"
      onCancel={(event) => {
        event.preventDefault();
        onBack();
      }}
    >
      <div className="version-review-heading">
        <div>
          <p>{t(categoryLabel[item.category])}</p>
          <h3 id="version-review-file-title">
            {item.after?.filename ?? item.before?.filename ?? item.file_id}
          </h3>
        </div>
        <button
          type="button"
          data-review-back
          className="button subtle"
          onClick={onBack}
        >
          {t("vrBack")}
        </button>
      </div>
      <div className="version-review-sides">
        {sides.map((file, index) => (
          <section key={pins[index]}>
            <h4>{t(index === 0 ? "versionBefore" : "versionAfter")}</h4>
            <code>{pins[index]}</code>
            {file ? (
              <>
                <strong>{file.filename}</strong>
                <code>{file.id}</code>
                <p>
                  {file.modality} · {bytes(file.size)}
                </p>
                <dl>
                  <div>
                    <dt>{t("versionAnnotationCount")}</dt>
                    <dd>{file.annotation_count}</dd>
                  </div>
                  <div>
                    <dt>{t("versionLabelCount")}</dt>
                    <dd>{file.label_count}</dd>
                  </div>
                </dl>
                <details>
                  <summary>{t("vrHash")}</summary>
                  <code>{file.sha256}</code>
                </details>
              </>
            ) : (
              <p>{t(index === 0 ? "vrAddedSide" : "vrRemovedSide")}</p>
            )}
          </section>
        ))}
      </div>
      <Suspense fallback={<p role="status">{t("loadingData")}</p>}>
        <EpisodeEvidence
          datasetId={datasetId}
          assetId={item.file_id}
          versions={authorized}
          report={report}
          onReportChange={onReportChange}
        />
      </Suspense>
    </dialog>
  );
}
