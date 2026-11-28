import { useI18n } from "../../i18n/useI18n";

import type { components } from "../../api/generated";

type Summary = components["schemas"]["VersionSummary"];

export function VersionSummary({
  before,
  after,
}: {
  before: Summary;
  after: Summary;
}) {
  const { t } = useI18n();
  const decisions = [
    ...new Set([
      ...Object.keys(before.evidence_decisions ?? {}),
      ...Object.keys(after.evidence_decisions ?? {}),
    ]),
  ].sort();
  return (
    <dl className="version-summary">
      <div>
        <dt>{t("versionAnnotationCount")}</dt>
        <dd>
          {before.annotation_count} → {after.annotation_count}
        </dd>
      </div>
      <div>
        <dt>{t("versionLabelCount")}</dt>
        <dd>
          {before.label_count} → {after.label_count}
        </dd>
      </div>
      <div>
        <dt>{t("versionQualityScore")}</dt>
        <dd>
          {before.quality_score} → {after.quality_score}
        </dd>
      </div>
      <div>
        <dt>{t("versionEvidenceDecisions")}</dt>
        <dd>
          {decisions.length ? (
            <ul className="version-decision-counts">
              {decisions.map((name) => (
                <li key={name}>
                  <span>
                    {name === "candidate" ||
                    name === "accepted" ||
                    name === "rejected"
                      ? t(name)
                      : name}
                  </span>
                  <strong>
                    {before.evidence_decisions?.[name] ?? 0} →{" "}
                    {after.evidence_decisions?.[name] ?? 0}
                  </strong>
                </li>
              ))}
            </ul>
          ) : (
            <span className="muted">{t("vpEvidenceEmpty")}</span>
          )}
        </dd>
      </div>
    </dl>
  );
}
