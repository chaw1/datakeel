import { useState } from "react";

import { useI18n } from "../../i18n/useI18n";

import { halfLifeDays, tierLabels, tiers } from "./RetentionInspectorApi";

import type { Inspection } from "./RetentionInspectorApi";

const plot = { left: 30, right: 570, top: 12, bottom: 158 };
const strengthY = (strength: number) =>
  plot.bottom - (strength * (plot.bottom - plot.top)) / 3;

export function RetentionInspectorChart({
  points,
  transitions,
}: Pick<Inspection, "points" | "transitions">) {
  const { locale, t } = useI18n();
  const last = points[points.length - 1];
  const [selectedDay, setDay] = useState(last.day);
  const day = Math.min(selectedDay, last.day);
  const point = points[day];
  const format = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });
  const dayX = (time: number) =>
    plot.left + (time / last.day) * (plot.right - plot.left);
  const coords = (time: number, value: number) =>
    [dayX(time), strengthY(value)].join(",");

  return (
    <section aria-labelledby="ret-curve" className="retention-chart">
      <h3 id="ret-curve">{t("retCurve")}</h3>
      <p>{t("retCurveHint")}</p>
      <svg viewBox="0 0 620 190" role="img" aria-label={t("retCurve")}>
        {[0, 1, 2, 3].map((val) => (
          <g key={val}>
            <line
              className="ret-grid"
              x1={plot.left}
              x2={plot.right}
              y1={strengthY(val)}
              y2={strengthY(val)}
            />
            <text
              x={plot.left - 8}
              y={strengthY(val)}
              textAnchor="end"
              dominantBaseline="middle"
            >
              {val}
            </text>
          </g>
        ))}
        {[0, last.day].map((val) => (
          <text
            key={val}
            x={dayX(val)}
            y={182}
            textAnchor={val === 0 ? "start" : "end"}
          >
            {t("retDay", { day: val })}
          </text>
        ))}
        {tiers.map((tier) => (
          <polyline
            key={tier}
            className={"ret-line ret-" + tier}
            points={points
              .map((sample) => coords(sample.day, sample[tier]))
              .join(" ")}
          />
        ))}
        <polyline
          className="ret-line ret-simulated"
          points={points
            .flatMap((sample) => [
              coords(sample.day, sample.before_strength),
              coords(sample.day, sample.strength),
            ])
            .join(" ")}
        />
        {transitions.map((event) => (
          <circle
            className="ret-transition"
            key={[event.day, event.cause, event.to_level].join("-")}
            cx={dayX(event.day)}
            cy={strengthY(event.strength)}
            r={3.5}
          />
        ))}
        <line
          className="ret-guide"
          x1={dayX(day)}
          x2={dayX(day)}
          y1={plot.top}
          y2={plot.bottom}
        />
        <circle
          className="ret-dot"
          cx={dayX(day)}
          cy={strengthY(point.strength)}
          r={4}
        />
      </svg>
      <label className="retention-scrubber">
        {t("retReadDay")}
        <input
          type="range"
          min={0}
          max={last.day}
          value={day}
          aria-valuetext={t("retDay", { day })}
          onChange={(event) => {
            setDay(Number(event.target.value));
          }}
        />
        <span>{t("retDay", { day })}</span>
      </label>
      <dl className="retention-values" aria-label={t("retDayValues", { day })}>
        <div className="ret-value-simulated">
          <dt>{t("retActive")}</dt>
          <dd>
            {t("retTierStrength", {
              tier: t(tierLabels[point.level]),
              strength: format.format(point.strength),
            })}
          </dd>
        </div>
        {tiers.map((tier) => (
          <div key={tier} className={"ret-value-" + tier}>
            <dt>
              {t("retHalfLife", {
                tier: t(tierLabels[tier]),
                days: halfLifeDays[tier],
              })}
            </dt>
            <dd>{format.format(point[tier])}</dd>
          </div>
        ))}
      </dl>
      <h4>{t("retTransitions")}</h4>
      {transitions.length === 0 ? (
        <p>{t("retNoTransitions")}</p>
      ) : (
        <>
          <p>{t("retTransitionHint")}</p>
          <table aria-label={t("retTransitions")}>
            <thead>
              <tr>
                <th scope="col">{t("retEventDay")}</th>
                <th scope="col">{t("retCause")}</th>
                <th scope="col">{t("retBeforeEvent")}</th>
                <th scope="col">{t("retAfterEvent")}</th>
              </tr>
            </thead>
            <tbody>
              {transitions.map((sample) => (
                <tr key={[sample.day, sample.cause, sample.to_level].join("-")}>
                  <th scope="row">{t("retDay", { day: sample.day })}</th>
                  <td>
                    {t(
                      sample.cause === "use" ? "retCauseUse" : "retCauseDecay",
                    )}
                  </td>
                  <td>
                    {t("retTierStrength", {
                      tier: t(tierLabels[sample.from_level]),
                      strength: format.format(sample.before_strength),
                    })}
                  </td>
                  <td>
                    {t("retTierStrength", {
                      tier: t(tierLabels[sample.to_level]),
                      strength: format.format(sample.strength),
                    })}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
