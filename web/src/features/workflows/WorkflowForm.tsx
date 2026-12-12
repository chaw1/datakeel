import { useState } from "react";

import { Icon } from "../../components/Icon";
import { Badge, Button, Input, Select, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";
import { useCompositionGuard } from "../../lib/useCompositionGuard";

import { formInputs, inputDefaults } from "./form";
import {
  stepLabel,
  inputLabel,
  workflowDescription,
  workflowName,
} from "./labels";
import { isReadStep } from "./presentation";

import type { Dataset } from "../../api/types";
import type { WorkflowDefinition, WorkflowStart } from "../../api/workflows";

export function WorkflowForm({
  definition,
  readTools = new Set<string>(),
  datasets,
  datasetId,
  busy,
  onStart,
}: {
  definition: WorkflowDefinition;
  readTools?: ReadonlySet<string>;
  datasets: Dataset[];
  datasetId: string;
  busy: boolean;
  onStart: (inputs: WorkflowStart["inputs"]) => void;
}) {
  const { t, locale } = useI18n();
  const composing = useCompositionGuard();
  const [values, setValues] = useState(() =>
    inputDefaults(definition, datasetId),
  );
  const [error, setError] = useState("");
  const update = (name: string, value: string) => {
    setValues((current) => ({ ...current, [name]: value }));
  };
  return (
    <Surface
      as="section"
      className="workflow-form-card"
      aria-label={t("workflowInputs")}
    >
      <h2>{workflowName(definition.id, t, definition.name)}</h2>
      <p className="muted">
        {workflowDescription(definition.id, t, definition.description)}
      </p>
      <div
        className="workflow-origins"
        role="group"
        aria-label={t("wfPolishStartOptions")}
      >
        <span>{t("wfPolishStartOptions")}</span>
        <Badge>
          <Icon name="user" size={14} />
          {t("wfPolishManual")}
        </Badge>
        {definition.triggers.keywords.length > 0 && (
          <Badge>
            <Icon name="agent" size={14} />
            {t("wfPolishSuggestion")}
          </Badge>
        )}
      </div>
      <details className="workflow-preview">
        <summary>
          {t("studioPreview", { count: definition.steps.length })}
        </summary>
        <ul>
          {definition.steps.map((step) => (
            <li key={step.id}>
              <span>{step.title?.[locale] ?? step.id}</span>
              <Badge tone={step.type === "approval" ? "warn" : "neutral"}>
                {step.type === "approval"
                  ? t("wfPolishGate")
                  : isReadStep(step, readTools)
                    ? t("wfPolishReadStep")
                    : stepLabel(step.type, t)}
              </Badge>
            </li>
          ))}
        </ul>
      </details>
      <h3>{t("workflowInputs")}</h3>
      <form
        className="workflow-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (busy || composing()) return;
          try {
            setError("");
            onStart(formInputs(definition, values, t));
          } catch (reason) {
            setError(reason instanceof Error ? reason.message : String(reason));
          }
        }}
      >
        {Object.entries(definition.inputs).map(([name, field]) => {
          const label = inputLabel(name, t);
          const fieldId = `workflow-input-${name}`;
          return (
            <div className="workflow-field" key={name}>
              <label htmlFor={fieldId}>
                {label}
                {field.required && (
                  <span className="muted small">
                    {" "}
                    · {t("workflowRequired")}
                  </span>
                )}
              </label>
              {name === "dataset_id" ? (
                <Select
                  id={fieldId}
                  value={values[name]}
                  disabled={busy}
                  required={field.required}
                  onBlur={(event) => {
                    update(name, event.target.value);
                  }}
                  onChange={(event) => {
                    update(name, event.target.value);
                  }}
                >
                  <option value="">{t("workflowDatasetRequired")}</option>
                  {values[name] &&
                    !datasets.some(
                      (dataset) => dataset.id === values[name],
                    ) && <option value={values[name]}>{values[name]}</option>}
                  {datasets.map((dataset) => (
                    <option key={dataset.id} value={dataset.id}>
                      {dataset.name}
                    </option>
                  ))}
                </Select>
              ) : ["object", "array"].includes(field.type) ? (
                <>
                  <textarea
                    id={fieldId}
                    rows={5}
                    value={values[name]}
                    required={field.required}
                    disabled={busy}
                    spellCheck={false}
                    onChange={(event) => {
                      update(name, event.target.value);
                    }}
                  />
                  <span className="muted small">{t("workflowJsonHint")}</span>
                </>
              ) : field.type === "boolean" ? (
                <input
                  id={fieldId}
                  type="checkbox"
                  checked={values[name] === "true"}
                  disabled={busy}
                  onChange={(event) => {
                    update(name, String(event.target.checked));
                  }}
                />
              ) : (
                <Input
                  id={fieldId}
                  type={
                    ["integer", "number"].includes(field.type)
                      ? "number"
                      : "text"
                  }
                  step={field.type === "integer" ? 1 : "any"}
                  value={values[name]}
                  required={field.required}
                  disabled={busy}
                  onChange={(event) => {
                    update(name, event.target.value);
                  }}
                />
              )}
            </div>
          );
        })}
        {error && (
          <p className="error-banner" role="alert">
            {error}
          </p>
        )}
        <Button
          type="submit"
          variant="primary"
          disabled={busy}
          onKeyDown={(event) => {
            if (composing(event.nativeEvent)) event.preventDefault();
          }}
        >
          {t(busy ? "workflowRunning" : "workflowStart")}
        </Button>
      </form>
    </Surface>
  );
}
