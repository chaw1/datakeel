import { useI18n } from "../../i18n/useI18n";
import { Releases } from "../releases/Releases";
import { TrainingSets } from "../training/TrainingSets";

import { DeliveryReview } from "./DeliveryReview";
import { VersionCompare } from "./VersionCompare";
import { Versions } from "./Versions";
import "./versions.css";
import "./version-polish.css";

import type { Version } from "../../api/types";

export function VersionWorkspace({
  versions,
  datasetId,
  onChanged,
}: {
  versions: Version[];
  datasetId: string;
  onChanged?: () => void;
}) {
  const { t } = useI18n();
  return (
    <div className="version-workspace">
      <DeliveryReview
        key={datasetId}
        versions={versions}
        datasetId={datasetId}
        onChanged={onChanged}
      />
      <VersionCompare
        key={datasetId}
        versions={versions}
        datasetId={datasetId}
      />
      <Releases
        versions={versions}
        datasetId={datasetId}
        onChanged={onChanged}
      />
      <section className="version-history" aria-label={t("versionHistory")}>
        <h3>{t("immutableManifestSnapshots")}</h3>
        <Versions versions={versions} datasetId={datasetId} />
      </section>
      <TrainingSets datasetId={datasetId} versions={versions} />
    </div>
  );
}
