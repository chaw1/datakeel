import { useState } from "react";

import { Badge, Button, Input, Select, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { previewFlowPolicy } from "./governanceInsightsApi";
import {
  dataset,
  otherDataset,
  policyExample,
  queryTool,
  writeTool,
} from "./GovernanceLabExamples";
import { useLabPreview } from "./GovernanceLabPreview";

import type {
  CapabilitySummary,
  PolicyDecision,
} from "./governanceInsightsApi";

const reasons = {
  allowed: "govPolicyReasonAllowed",
  flow_actor: "govPolicyReasonActor",
  flow_dataset: "govPolicyReasonDataset",
  flow_expired: "govPolicyReasonExpired",
  flow_tool: "govPolicyReasonTool",
  flow_origin: "govPolicyReasonOrigin",
  flow_arguments: "govPolicyReasonArguments",
} as const;

function Summary({
  title,
  decision,
  capabilities,
}: {
  title: string;
  decision: PolicyDecision;
  capabilities: CapabilitySummary;
}) {
  const { t } = useI18n();
  return (
    <section className="gov-policy-result" aria-label={title}>
      <div className="gov-policy-verdict">
        <h4>{title}</h4>
        <Badge tone={decision.allowed ? "ok" : "danger"} dot>
          {t(decision.allowed ? "govPolicyAllowed" : "govPolicyBlocked")}
        </Badge>
      </div>
      <p>
        {t(reasons[decision.reason])} <code>{decision.reason}</code>
      </p>
      <div className="gov-policy-tools">
        <span>{t("govPolicyTools")}</span>
        {capabilities.tools.length
          ? capabilities.tools.map((name) => <code key={name}>{name}</code>)
          : t("govPolicyNone")}
      </div>
      <div className="gov-policy-tools">
        <span>{t("govPolicyOrigins")}</span>
        {capabilities.origins.length
          ? capabilities.origins.map((origin) => (
              <code key={origin}>{origin}</code>
            ))
          : t("govPolicyNone")}
      </div>
      <small>
        {t("govPolicyCounts", {
          rules: capabilities.argument_rules,
          targets: capabilities.targets,
        })}
      </small>
    </section>
  );
}

export function GovernanceLabPolicy({ actor }: { actor: string }) {
  const { t } = useI18n();
  const [tool, setTool] = useState(queryTool);
  const [target, setTarget] = useState(dataset);
  const [tighten, setTighten] = useState(true);
  const preview = useLabPreview(previewFlowPolicy);
  function check(name: string, value: string) {
    setTool(name);
    setTarget(value);
    void preview.run(policyExample(actor, name, value, tighten));
  }

  return (
    <Surface
      as="section"
      className="gov-lab-card"
      aria-label={t("govPolicyTitle")}
    >
      <h3>{t("govPolicyTitle")}</h3>
      <p>{t("govPolicyIntro", { dataset })}</p>
      <div className="gov-actions">
        <Button
          size="sm"
          onClick={() => {
            check(queryTool, dataset);
          }}
        >
          {t("govPolicyQueryExample")}
        </Button>
        <Button
          size="sm"
          onClick={() => {
            check(writeTool, otherDataset);
          }}
        >
          {t("govPolicyWriteExample")}
        </Button>
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          check(tool, target);
        }}
      >
        <div className="gov-inputs">
          <label>
            {t("govPolicyTool")}
            <Select
              value={tool}
              onChange={(e) => {
                setTool(e.target.value);
                preview.reset();
              }}
            >
              <option value={queryTool}>{queryTool}</option>
              <option value={writeTool}>{writeTool}</option>
            </Select>
          </label>
          <label>
            {t("govPolicyTarget")}
            <Input
              mono
              required
              value={target}
              onChange={(e) => {
                setTarget(e.target.value);
                preview.reset();
              }}
            />
          </label>
        </div>
        <label className="gov-check">
          <input
            type="checkbox"
            checked={tighten}
            onChange={(e) => {
              setTighten(e.target.checked);
              preview.reset();
            }}
          />
          {t("govPolicyTighten")}
        </label>
        <Button
          type="submit"
          variant="primary"
          icon="rules"
          disabled={preview.loading}
        >
          {t("govPolicyCheck")}
        </Button>
      </form>
      {preview.loading && <p role="status">{t("govPreviewWorking")}</p>}
      {preview.error && (
        <p className="error-banner" role="alert">
          {t("govPolicyFailure")}
        </p>
      )}
      {preview.result && (
        <div className="gov-policy-results" aria-live="polite">
          <Summary
            title={t("govPolicyBefore")}
            decision={preview.result.before_decision}
            capabilities={preview.result.before}
          />
          {tighten && (
            <Summary
              title={t("govPolicyAfter")}
              decision={preview.result.decision}
              capabilities={preview.result.after}
            />
          )}
        </div>
      )}
    </Surface>
  );
}
