# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render saved Golden evidence with the same case transitions as the Ops API."""

from datakeel.core.harness_eval import EvalReport
from datakeel.storage.harness_ops import diff_evaluations


def cell(value: object) -> str:
    """Escape table separators, markup and line breaks in untrusted identifiers."""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace("|", "&#124;")
        .replace("\n", " ")
        .replace("\r", " ")
        .replace("`", "&#96;")
    )


def _rate(report: EvalReport) -> str:
    return (
        f"{report.passed}/{report.total} ({report.passed / report.total:.1%})"
        if report.total
        else "n/a"
    )


def _summary_rows(current: EvalReport, previous: EvalReport | None) -> list[tuple[object, ...]]:
    difference = diff_evaluations(current, previous)
    latency = current.total_latency_ms
    old_latency = previous.total_latency_ms if previous else None
    return [
        ("Evaluation", previous.id if previous else "—", current.id, "—"),
        ("Provider", previous.provider if previous else "—", current.provider, "—"),
        ("Model", previous.model if previous else "—", current.model, "—"),
        (
            "Pass rate",
            _rate(previous) if previous else "—",
            _rate(current),
            f"{current.passed / current.total - previous.passed / previous.total:+.1%}"
            if previous and previous.total and current.total
            else "—",
        ),
        (
            "Tokens",
            previous.total_tokens if previous else "—",
            current.total_tokens,
            difference.token_delta,
        ),
        (
            "Cost USD",
            previous.total_cost_usd if previous else "—",
            current.total_cost_usd,
            difference.cost_delta,
        ),
        (
            "Latency ms",
            old_latency,
            latency,
            latency - old_latency if latency is not None and old_latency is not None else None,
        ),
    ]


def evaluation_markdown(current: EvalReport, previous: EvalReport | None = None) -> str:
    """Show A=previous, B=current with explicit additions, removals and unknown latency."""
    difference = diff_evaluations(current, previous)
    lines = [
        "# Golden evaluation",
        "",
        "A = previous; B = current. Deltas are B - A.",
        "",
        "| Metric | A | B | Delta |",
        "| --- | --- | --- | --- |",
    ]
    rows = _summary_rows(current, previous)
    lines.extend(
        "| " + " | ".join(cell(v if v is not None else "unknown") for v in row) + " |"
        for row in rows
    )
    lines.extend(["", f"Regressions: {len(difference.regressed)}; fixes: {len(difference.fixed)}."])
    if difference.suite_digest_changed:
        lines.extend(["", "Suite digests differ; additions/removals are shown separately."])
    lines.extend(
        [
            "",
            "| Case | Transition | Token delta | Cost delta USD | Latency delta ms |",
            "| --- | --- | ---: | ---: | ---: |",
        ]
    )
    before = {case.id: case for case in previous.cases} if previous else {}
    after = {case.id: case for case in current.cases}
    for case in difference.cases:
        a, b = before.get(case.case_id), after.get(case.case_id)
        elapsed = (
            b.latency_ms - a.latency_ms
            if a and b and a.latency_ms is not None and b.latency_ms is not None
            else "unknown"
        )
        row = (case.case_id, case.status, case.token_delta, case.cost_delta, elapsed)
        lines.append("| " + " | ".join(cell(v if v is not None else "—") for v in row) + " |")
    return "\n".join(lines) + "\n"
