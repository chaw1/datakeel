import type { Locale } from "../../i18n/context";

export function isReadStep(
  step: { type: string; tool?: string | null },
  readTools: ReadonlySet<string>,
) {
  return (
    step.type === "parallel_tools" ||
    (step.type === "tool" && !!step.tool && readTools.has(step.tool))
  );
}

export function stepDuration(
  start: string | null | undefined,
  end: string | null | undefined,
  locale: Locale,
) {
  if (!start || !end) return null;
  const elapsed = Date.parse(end) - Date.parse(start);
  if (!Number.isFinite(elapsed) || elapsed < 0) return null;
  const unit =
    elapsed < 1000 ? "millisecond" : elapsed < 60000 ? "second" : "minute";
  const divisor = { millisecond: 1, second: 1000, minute: 60000 }[unit];
  return new Intl.NumberFormat(locale, {
    style: "unit",
    unit,
    unitDisplay: "short",
    maximumFractionDigits: 2,
  }).format(elapsed / divisor);
}
