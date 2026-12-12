import { useState } from "react";

import { PageHeader, Select, Surface } from "../components/ui";
import { activeDatasetId } from "../features/copilot/viewSelection";
import { EvidenceExplorer } from "../features/evidence/EvidenceExplorer";
import { useI18n } from "../i18n/useI18n";

import type { Dataset } from "../api/types";
import type { LineageTarget } from "../app/navigation";

export function EvidencePage({
  datasets,
  datasetId,
  onDataChanged,
  onOpenReceipt,
}: {
  datasets: Dataset[];
  datasetId: string;
  onDataChanged: () => void;
  onOpenReceipt: (target: LineageTarget) => void;
}) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState("");
  const preferred = datasets.find(
    (item) => item.metadata.evidence_samples === true,
  )?.id;
  const active = activeDatasetId(datasets, chosen, preferred, datasetId);
  return (
    <div className="evidence-page">
      <PageHeader
        className="evidence-page-heading"
        titleClassName="page-title"
        title={t("evidenceNav")}
        actions={
          <label className="dataset-selector">
            {t("evDataset")}
            <Select
              value={active}
              onBlur={(event) => {
                if (active !== event.target.value)
                  setChosen(event.target.value);
              }}
              onChange={(event) => {
                setChosen(event.target.value);
              }}
            >
              {datasets.map((dataset) => (
                <option key={dataset.id} value={dataset.id}>
                  {dataset.name}
                </option>
              ))}
            </Select>
          </label>
        }
      />
      {active ? (
        <EvidenceExplorer
          key={active}
          datasetId={active}
          onDataChanged={onDataChanged}
          onOpenReceipt={onOpenReceipt}
          dataset={datasets.find((item) => item.id === active)}
        />
      ) : (
        <Surface className="evidence-empty" data-empty-kind="data">
          <h3>{t("evNoData")}</h3>
          <p>{t("polishNoDataHint")}</p>
          <a className="button ui-button" href="#/datasets">
            {t("evAddData")}
          </a>
        </Surface>
      )}
    </div>
  );
}
