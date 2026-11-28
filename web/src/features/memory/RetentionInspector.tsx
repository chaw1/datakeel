import { useState } from "react";

import { Button, Input, Select, Surface } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import {
  halfLifeDays,
  inspectRetention,
  parseUseDays,
  tierLabels,
  tiers,
} from "./RetentionInspectorApi";
import { RetentionInspectorChart } from "./RetentionInspectorChart";

import type { Inspection, Tier } from "./RetentionInspectorApi";
import type { Locale, Translate } from "../../i18n/context";

import "./retention-inspector.css";

interface Draft {
  left: string;
  right: string;
  level: Tier;
  strength: string;
  days: string;
  uses: string;
}

function example(t: Translate, language: Locale): Draft {
  return {
    left: t(language === "en" ? "retEnLeft" : "retZhLeft"),
    right: t(language === "en" ? "retEnRight" : "retZhRight"),
    level: "ephemeral",
    strength: "1",
    days: "60",
    uses: "1, 1, 4",
  };
}

function reasonText(t: Translate, reason: string) {
  switch (reason) {
    case "scope":
      return t("retScope");
    case "numeric":
      return t("retNumeric");
    case "polarity":
      return t("retPolarity");
    case "fact_format":
      return t("retFormat");
    default:
      return t("retSlot");
  }
}

export function RetentionInspector() {
  const { locale, t } = useI18n();
  const [draft, setDraft] = useState(() => example(t, locale));
  const [result, setResult] = useState<Inspection | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function edit(changes: Partial<Draft>) {
    setDraft({ ...draft, ...changes });
    setResult(null);
    setError("");
  }

  async function inspect(input: Draft) {
    const days = Number(input.days);
    const useDays = parseUseDays(input.uses, days);
    setResult(null);
    if (!useDays) {
      setError(t("retInvalidUses", { days }));
      return;
    }
    setBusy(true);
    setError("");
    try {
      setResult(
        await inspectRetention({
          left: { content: input.left.trim() },
          right: { content: input.right.trim() },
          initial_level: input.level,
          initial_strength: Number(input.strength),
          days,
          use_days: useDays,
        }),
      );
    } catch (reason) {
      setError(
        t("retFailed", {
          error: reason instanceof Error ? reason.message : String(reason),
        }),
      );
    } finally {
      setBusy(false);
    }
  }

  function runExample(language: Locale) {
    const input = example(t, language);
    setDraft(input);
    void inspect(input);
  }

  return (
    <Surface
      as="section"
      aria-labelledby="ret-title"
      className="retention-inspector"
    >
      <header>
        <h2 id="ret-title">{t("retTitle")}</h2>
        <p>{t("retIntro")}</p>
      </header>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void inspect(draft);
        }}
      >
        <fieldset disabled={busy}>
          <legend>{t("retConflict")}</legend>
          <div className="retention-examples">
            <Button
              size="sm"
              onClick={() => {
                runExample("en");
              }}
            >
              {t("retRunEn")}
            </Button>
            <Button
              size="sm"
              onClick={() => {
                runExample("zh");
              }}
            >
              {t("retRunZh")}
            </Button>
          </div>
          <div className="retention-candidates">
            {(["left", "right"] as const).map((side) => (
              <label key={side}>
                {t(side === "left" ? "retLeft" : "retRight")}
                <textarea
                  rows={2}
                  required
                  maxLength={6000}
                  value={draft[side]}
                  onChange={(event) => {
                    edit({ [side]: event.target.value });
                  }}
                />
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset disabled={busy}>
          <legend>{t("retSimulator")}</legend>
          <div className="retention-controls">
            <label>
              {t("retInitialLevel")}
              <Select
                value={draft.level}
                onBlur={(event) => {
                  if (event.target.value !== draft.level)
                    edit({ level: event.target.value as Tier });
                }}
                onChange={(event) => {
                  edit({ level: event.target.value as Tier });
                }}
              >
                {tiers.map((tier) => (
                  <option key={tier} value={tier}>
                    {t("retHalfLife", {
                      tier: t(tierLabels[tier]),
                      days: halfLifeDays[tier],
                    })}
                  </option>
                ))}
              </Select>
            </label>
            <label>
              {t("retInitialStrength")}
              <Input
                required
                type="number"
                min="0.05"
                max="3"
                step="any"
                value={draft.strength}
                onChange={(event) => {
                  edit({ strength: event.target.value });
                }}
              />
            </label>
            <label>
              {t("retDays")}
              <Input
                required
                type="number"
                min="1"
                max="365"
                step="1"
                value={draft.days}
                onChange={(event) => {
                  edit({ days: event.target.value });
                }}
              />
            </label>
            <label>
              {t("retUses")}
              <Input
                value={draft.uses}
                aria-describedby="ret-use-hint"
                maxLength={400}
                onChange={(event) => {
                  edit({ uses: event.target.value });
                }}
              />
            </label>
          </div>
          <p id="ret-use-hint">{t("retUsesHint")}</p>
        </fieldset>
        <Button
          type="submit"
          variant="primary"
          disabled={busy || !draft.left.trim() || !draft.right.trim()}
        >
          {t(busy ? "retRunning" : "retRun")}
        </Button>
        {error && (
          <p role="alert" className="error-text">
            {error}
          </p>
        )}
      </form>
      {result && (
        <div className="retention-results">
          <div
            className={result.veto ? "retention-veto" : "retention-clear"}
            role="status"
          >
            <strong>{t(result.veto ? "retVeto" : "retClear")}</strong>
            {result.reason && (
              <p>
                {t("retField")}{" "}
                <mark>{result.reason.replace(/^slot:/, "")}</mark>{" "}
                {reasonText(t, result.reason)}
              </p>
            )}
          </div>
          <RetentionInspectorChart
            points={result.points}
            transitions={result.transitions}
          />
        </div>
      )}
    </Surface>
  );
}
