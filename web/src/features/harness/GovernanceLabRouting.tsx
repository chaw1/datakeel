import { useState } from "react";

import { Button, Input, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { money } from "../traces/format";

import { previewCalibration } from "./governanceInsightsApi";
import { routingExample } from "./GovernanceLabExamples";
import { useLabPreview } from "./GovernanceLabPreview";

import type { RoutingPreview } from "./governanceInsightsApi";

function CalibrationResult({ result }: { result: RoutingPreview }) {
  const { locale, t } = useI18n();
  const { metrics } = result;
  const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 4 });
  const percent = new Intl.NumberFormat(locale, {
    style: "percent",
    maximumFractionDigits: 2,
  });
  const cost = Number(metrics.expected_cost);
  const baseline = Number(metrics.always_strong_cost);
  return (
    <div className="gov-calibration-result" aria-live="polite">
      <dl className="gov-metrics">
        <div>
          <dt>{t("govRoutingJoint")}</dt>
          <dd>{percent.format(metrics.joint_accepted_error_rate)}</dd>
        </div>
        <div>
          <dt>{t("govRoutingAbstention")}</dt>
          <dd>{percent.format(metrics.abstention_rate)}</dd>
        </div>
        <div>
          <dt>{t("govRoutingCascadeCost")}</dt>
          <dd>{money(metrics.expected_cost, locale)}</dd>
        </div>
        <div>
          <dt>{t("govRoutingStrongBaseline")}</dt>
          <dd>{money(metrics.always_strong_cost, locale)}</dd>
        </div>
      </dl>
      {baseline > 0 && (
        <p className="gov-cost-delta">
          {t(
            cost === baseline
              ? "govRoutingEqual"
              : cost < baseline
                ? "govRoutingSaving"
                : "govRoutingPremium",
            { delta: percent.format(Math.abs(baseline - cost) / baseline) },
          )}
        </p>
      )}
      <table className="gov-calibration-table">
        <caption>{t("govRoutingTable")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("govRoutingEndpoint")}</th>
            <th scope="col">{t("govRoutingRate")}</th>
          </tr>
        </thead>
        <tbody>
          {result.endpoints.map((end, index) => (
            <tr key={end}>
              <td>{number.format(end)}</td>
              <td>
                <div className="gov-rate">
                  <span aria-hidden="true">
                    <i
                      style={{ width: String(result.rates[index] * 100) + "%" }}
                    />
                  </span>
                  {percent.format(result.rates[index])}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <dl className="gov-reliability">
        <div>
          <dt>{t("govRoutingBrier")}</dt>
          <dd>
            {metrics.brier_score === null
              ? t("govNoEstimate")
              : number.format(metrics.brier_score)}
          </dd>
        </div>
        <div>
          <dt>{t("govRoutingEce")}</dt>
          <dd>
            {metrics.ece === null
              ? t("govNoEstimate")
              : number.format(metrics.ece)}
          </dd>
        </div>
      </dl>
    </div>
  );
}

export function GovernanceLabRouting() {
  const { t } = useI18n();
  const [alpha, setAlpha] = useState("0.2");
  const [cheapCost, setCheapCost] = useState("0.001");
  const [strongCost, setStrongCost] = useState("0.008");
  const preview = useLabPreview(previewCalibration);
  const input = routingExample(
    Number(alpha),
    Number(cheapCost),
    Number(strongCost),
  );
  const alphaError = alpha !== "" && !(input.alpha > 0 && input.alpha < 1);
  return (
    <Surface
      as="section"
      className="gov-lab-card"
      aria-label={t("govRoutingTitle")}
    >
      <h3>{t("govRoutingTitle")}</h3>
      <p>
        {t("govRoutingIntro", {
          fit: input.calibration.length,
          holdout: input.evaluation.length,
        })}
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!alphaError) void preview.run(input);
        }}
      >
        <div className="gov-inputs gov-cost-inputs">
          <label>
            {t("govRoutingAlpha")}
            <Input
              type="number"
              required
              min="0"
              max="1"
              step="any"
              value={alpha}
              aria-invalid={alphaError}
              onChange={(e) => {
                setAlpha(e.target.value);
                preview.reset();
              }}
            />
          </label>
          <label>
            {t("govRoutingCheap")}
            <Input
              type="number"
              required
              min="0"
              step="any"
              value={cheapCost}
              onChange={(e) => {
                setCheapCost(e.target.value);
                preview.reset();
              }}
            />
          </label>
          <label>
            {t("govRoutingStrong")}
            <Input
              type="number"
              required
              min="0"
              step="any"
              value={strongCost}
              onChange={(e) => {
                setStrongCost(e.target.value);
                preview.reset();
              }}
            />
          </label>
        </div>
        {alphaError && <p role="alert">{t("govRoutingAlphaError")}</p>}
        <Button
          type="submit"
          variant="primary"
          icon="activity"
          disabled={alphaError || preview.loading}
        >
          {t("govRoutingRun")}
        </Button>
      </form>
      {preview.loading && <p role="status">{t("govPreviewWorking")}</p>}
      {preview.error && (
        <p className="error-banner" role="alert">
          {t("govRoutingFailure")}
        </p>
      )}
      {preview.result && <CalibrationResult result={preview.result} />}
    </Surface>
  );
}
