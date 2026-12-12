import type { ActionRun } from "../../api/types";
import type { DatasetSummary } from "../../app/useDashboard";

export function actionSubject(run: ActionRun, datasets: DatasetSummary[]) {
  const inputs = run.receipt?.inputs ?? [];
  const columns = inputs.filter((input) => input.asset_type === "column");
  if (columns.length === 1) {
    const path = columns[0].asset_id;
    return path.split("/").slice(-2).join(".") || run.id.slice(0, 8);
  }
  const sources = inputs.filter((input) => input.asset_type === "dataset");
  if (sources.length === 1) {
    const target = datasets.find(
      (dataset) => dataset.id === sources[0].asset_id,
    );
    if (target) return target.name;
  }
  return run.id.slice(0, 8);
}
