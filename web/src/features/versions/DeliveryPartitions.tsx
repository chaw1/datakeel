import { trainingPath } from "../../api/training";
import { ResourceState } from "../../components/ResourceState";
import { useI18n } from "../../i18n/useI18n";
import { useResource } from "../../lib/useResource";

import type { SplitSet } from "../../api/training";

const partitionLabels = {
  train: "trainingTrain",
  val: "trainingVal",
  test: "trainingTest",
} as const;

export function DeliveryPartitions({
  datasetId,
  split,
  baselineId,
}: {
  datasetId: string;
  split: SplitSet;
  baselineId?: string;
}) {
  const { t } = useI18n();
  const splits = useResource<SplitSet[]>(
    baselineId ? `${trainingPath(datasetId, baselineId)}/splits` : null,
  );
  const baseline = splits.value?.find(
    (item) =>
      item.version_id === baselineId &&
      item.request.name === split.request.name &&
      item.request.source === "directory",
  );
  const maximum = Math.max(
    1,
    ...split.distributions.map((item) => item.count),
    ...(baseline?.distributions.map((item) => item.count) ?? []),
  );
  const columns = baselineId ? [baseline, split] : [split];
  return (
    <div
      role="group"
      className="delivery-partition-chart"
      aria-label={t("trainingDistribution")}
    >
      <h4>{t("vpPartitions")}</h4>
      <ResourceState {...splits} onRetry={splits.reload} />
      {splits.value && !baseline && (
        <p className="muted">{t("vpNoBaselineSplit")}</p>
      )}
      <table>
        <thead>
          <tr>
            <th scope="col">{t("trainingSet")}</th>
            {baselineId && <th scope="col">{t("deliveryBaseline")}</th>}
            <th scope="col">{t("deliveryCandidate")}</th>
          </tr>
        </thead>
        <tbody>
          {(
            Object.keys(partitionLabels) as (keyof typeof partitionLabels)[]
          ).map((name) => (
            <tr key={name}>
              <th scope="row">{t(partitionLabels[name])}</th>
              {columns.map((item, index) => {
                const count =
                  item?.distributions.find((part) => part.split === name)
                    ?.count ?? 0;
                return (
                  <td key={index}>
                    {item ? (
                      <div
                        className="delivery-partition-value"
                        data-candidate={item === split}
                      >
                        <span
                          className="delivery-partition-track"
                          aria-hidden="true"
                        >
                          <span
                            style={{
                              width: `${String((100 * count) / maximum)}%`,
                            }}
                          />
                        </span>
                        <strong>{count}</strong>
                      </div>
                    ) : (
                      "—"
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
