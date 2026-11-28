import { Badge } from "../components/ui";
import { VersionWorkspace } from "../features/versions/VersionWorkspace";
import { useI18n } from "../i18n/useI18n";

import type { DatasetData } from "../api/types";

export function VersionsPage({
  data,
  selectedId,
}: {
  data: DatasetData;
  selectedId: string;
}) {
  const { t } = useI18n();
  return (
    <section className="versions-page">
      <header className="page-heading">
        <div>
          <h2>{t("versionHistory")}</h2>
          <p>
            {t("eachVersionPreservesACompleteFileManifestAndContentHashes")}
          </p>
        </div>
        <Badge>
          {data.versions.length}{" "}
          {t("snapshots", { count: data.versions.length })}
        </Badge>
      </header>
      <VersionWorkspace versions={data.versions} datasetId={selectedId} />
    </section>
  );
}
