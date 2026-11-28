import { Badge } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { AuditTable } from "./AuditTable";

import type { MetricVerificationResult } from "./metricSchemas";

const outcomes = {
  COUNTEREXAMPLE: { label: "auditCounterexample", tone: "warn" },
  NO_COUNTEREXAMPLE_WITHIN_BUDGET: { label: "auditAgreement", tone: "neutral" },
  UNRESOLVED: { label: "auditUnresolved", tone: "warn" },
} as const;

const differences = {
  compiler: "auditCompilerDifference",
  reference_compiler: "auditReferenceDifference",
  revision: "auditRevisionDifference",
} as const;

export function MetricResults({
  report,
}: {
  report: MetricVerificationResult;
}) {
  const { t } = useI18n();
  const outcome = outcomes[report.status];
  const witness = report.witness;
  const replay = report.witness_json;

  return (
    <>
      <p>
        <Badge tone={outcome.tone}>{t(outcome.label)}</Badge>{" "}
        {t("auditInstances", {
          count: report.instances,
          max: report.scope.max_instances,
        })}
      </p>
      {report.reason && <p>{report.reason}</p>}
      {witness && (
        <>
          <p>{t(differences[witness.difference])}</p>
          <AuditTable
            title={t("auditFixture")}
            columns={witness.request.profile.columns.map(
              (column) => column.name,
            )}
            rows={witness.rows}
            cells={(row) => row.map((value) => JSON.stringify(value))}
            empty={t("auditEmptyFixture")}
          />
          {(
            [
              ["auditActual", witness.actual],
              ["auditExpected", witness.expected],
            ] as const
          ).map(([label, result]) => (
            <AuditTable
              key={label}
              title={t(label)}
              columns={result.columns}
              rows={result.rows}
              cells={(row) => row.map((value) => JSON.stringify(value))}
            />
          ))}
          {replay && (
            <details>
              <summary>{t("auditReplay")}</summary>
              <a
                className="text-button"
                href={`data:application/json;charset=utf-8,${encodeURIComponent(replay)}`}
                download="sql-witness.json"
              >
                {t("auditDownloadWitness")}
              </a>
              <pre>{replay}</pre>
            </details>
          )}
        </>
      )}
    </>
  );
}
