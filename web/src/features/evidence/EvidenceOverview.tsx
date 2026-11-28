import { TriState } from "../../components/TriState";
import { useI18n } from "../../i18n/useI18n";

import { assertionValue, stateLabel } from "./assertions";

import type { EvidenceSample } from "../../api/types";

export function EvidenceOverview({ items }: { items: EvidenceSample[] }) {
  const { t } = useI18n();
  const assertions = items.flatMap((item) => item.assertions);
  return (
    <section className="evidence-overview" aria-label={t("polishPageEvidence")}>
      <div>
        <span className="eyebrow">{t("polishPageEvidence")}</span>
        <strong>
          {t("polishCandidateCount", {
            count: assertions.filter((item) => item.status === "candidate")
              .length,
          })}
        </strong>
      </div>
      <dl className="evidence-state-totals">
        {(["present", "absent", "unknown"] as const).map((state) => (
          <div key={state} className={`evidence-state-total ${state}`}>
            <dt>
              <TriState value={state} />
              <span>{t(stateLabel(state))}</span>
            </dt>
            <dd>
              {
                assertions.filter((item) => assertionValue(item) === state)
                  .length
              }
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
