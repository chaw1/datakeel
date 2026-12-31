# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render a recheck summary as an internal Markdown report and a short terminal answer.

Every number names its denominator, machine observations and human records sit in separate
sections, set-aside case files are listed before anything is counted, and every open item
points back to pairs, imports, labels or finding keys.
"""

from datakeel.cli.audit_recheck_report import short_key
from datakeel.cli.recheck_case_text import Lang, tool_version
from datakeel.cli.recheck_summary_cases import cell, dataset_name, pairs_table, set_aside
from datakeel.cli.recheck_summary_text import text
from datakeel.delivery.recheck_summary_models import (
    MergedCause,
    SummaryDataset,
    SummaryIssue,
    SummaryObservation,
    SummaryOpenItem,
    SummaryRecord,
)

MARKDOWN_FILE = "summary.md"
JSON_FILE = "summary.json"
_REFS = 8


def _refs(refs: tuple[str, ...], lang: Lang) -> str:
    shown = [f"`{cell(short_key(ref))}`" for ref in refs[:_REFS]]
    if len(refs) > _REFS:
        shown.append(text(lang, "more", count=len(refs) - _REFS))
    return ", ".join(shown)


def _open_text(item: SummaryOpenItem, lang: Lang) -> str:
    return text(
        lang,
        "open_item",
        kind=item.kind,
        dataset=dataset_name(item.dataset, lang),
        count=item.count,
        what=text(lang, f"open_{item.kind}"),
        refs=_refs(item.refs, lang),
    )


def _cause_count(record: SummaryRecord, cause: MergedCause) -> int:
    return sum(row[cause] for row in record.recorded.causes.values())


def _cause_answer(record: SummaryRecord, lang: Lang) -> str:
    gone = sum(sum(row.values()) for row in record.recorded.causes.values())
    if not gone:
        return text(lang, "answer_no_gone")
    missing = _cause_count(record, "unknown")
    unexplained = _cause_count(record, "unexplained")
    conflict = _cause_count(record, "conflict")
    return text(
        lang,
        "answer_causes",
        open=missing + unexplained + conflict,
        gone=gone,
        missing=missing,
        unexplained=unexplained,
        conflict=conflict,
    )


def _dataset_line(row: SummaryDataset, lang: Lang) -> str:
    return "   - " + text(
        lang,
        "dataset_line",
        dataset=dataset_name(row.dataset, lang),
        status=text(lang, f"status_{row.status}"),
        confirmed=row.true_leak,
        issues=row.issues,
    )


def answers(record: SummaryRecord, lang: Lang) -> list[str]:
    """Answer which datasets are confirmed, how much people confirmed, why, and what is next."""
    confirmed = [
        dataset_name(row.dataset, lang) for row in record.datasets if row.status == "confirmed"
    ]
    verdicts = record.recorded.verdicts
    first = (
        text(lang, "answer_first", item=_open_text(record.open_items[0], lang))
        if record.open_items
        else text(lang, "answer_nothing")
    )
    people = text(
        lang,
        "answer_people",
        confirmed=verdicts["true_leak"],
        issues=record.measured.issues,
        present=sum(row.true_leak_present_now for row in record.datasets),
        rejected=verdicts["not_a_leak"],
        conflict=verdicts["conflict"],
        unknown=verdicts["unknown"],
    )
    names = ", ".join(confirmed) or text(lang, "none")
    return [
        "1. " + text(lang, "answer_datasets", names=names),
        *(_dataset_line(row, lang) for row in record.datasets),
        "2. " + people,
        "3. " + _cause_answer(record, lang),
        "4. " + first,
    ]


def _scope(record: SummaryRecord, lang: Lang) -> list[str]:
    counted = sum(pair.counted for pair in record.pairs)
    counts = text(
        lang,
        "scope_counts",
        imports=len(record.imports),
        aside=record.uncounted.case_files,
        pairs=len(record.pairs),
        repeats=sum(row.duplicate for row in record.imports),
        counted=counted,
        uncounted=len(record.pairs) - counted,
    )
    sentences = [counts, text(lang, "scope_identity")]
    sentences += [
        text(lang, "scope_check", scope=scope, count=count)
        for scope, count in record.scopes.items()
    ]
    if len(record.scopes) > 1:
        sentences.append(text(lang, "scope_mixed", count=len(record.scopes)))
    if not record.scopes:
        sentences.append(text(lang, "scope_none"))
    return ["", text(lang, "scope_title"), "", *(f"- {sentence}" for sentence in sentences)]


def _aside(record: SummaryRecord, lang: Lang) -> list[str]:
    rows = set_aside(record, lang)
    return ["", text(lang, "aside_title"), "", *(rows or [text(lang, "aside_none")])]


def _datasets(record: SummaryRecord, lang: Lang) -> list[str]:
    lines = ["", text(lang, "datasets_title"), "", text(lang, "datasets_head"), "|---" * 9 + "|"]
    for row in record.datasets:
        cells = (
            dataset_name(row.dataset, lang),
            text(lang, f"status_{row.status}"),
            f"{row.pairs} ({row.counted_pairs}, {row.set_aside})",
            str(row.issues),
            str(row.present_now),
            str(row.true_leak),
            str(row.not_a_leak),
            str(row.unknown),
            str(row.conflict),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def _measured(record: SummaryRecord, lang: Lang) -> list[str]:
    measured = record.measured
    issues = text(lang, "measured_issues", issues=measured.issues, present=measured.present_now)
    status = text(
        lang,
        "measured_status",
        still=measured.still_present,
        gone=measured.no_longer_present,
        single=measured.single_split,
        absent=measured.content_absent,
        unmatched=measured.not_matched,
        new=measured.new,
    )
    links = text(
        lang,
        "measured_links",
        related=measured.no_longer_present_with_related_new,
        cross=measured.cross_rule_issues,
    )
    copies = text(
        lang,
        "measured_copies",
        located=measured.copies_located,
        unknown=measured.copies_unknown,
        multi=measured.multi_copy_issues,
    )
    return [
        "",
        text(lang, "measured_title"),
        "",
        *(f"- {sentence}" for sentence in (issues, status, links, copies)),
        "",
        text(lang, "measured_note"),
    ]


def _cause_rows(record: SummaryRecord, lang: Lang) -> list[str]:
    rows: list[str] = []
    for reason, row in record.recorded.causes.items():
        cells = [text(lang, f"reason_{reason}"), *(str(count) for count in row.values())]
        rows.append("| " + " | ".join(cells) + " |")
    return rows


def _recorded(record: SummaryRecord, lang: Lang) -> list[str]:
    recorded = record.recorded
    counted = sum(pair.counted for pair in record.pairs)
    fix = recorded.fix_note
    verdicts = text(lang, "recorded_verdicts", issues=record.measured.issues, **recorded.verdicts)
    coverage = text(lang, "recorded_coverage", sides=2 * counted, **recorded.coverage)
    notes = text(
        lang,
        "recorded_fix_note",
        pairs=counted,
        consistent=fix["consistent"],
        inconsistent=fix["inconsistent"],
        none=fix["no_fix_note"],
        unknown=fix["unknown"],
        conflict=fix["conflict"],
    )
    return [
        "",
        text(lang, "recorded_title"),
        "",
        f"- {verdicts}",
        "",
        text(lang, "recorded_causes", gone=record.measured.no_longer_present),
        "",
        text(lang, "causes_head"),
        "|---" * 7 + "|",
        *_cause_rows(record, lang),
        "",
        f"- {coverage}",
        f"- {notes}",
    ]


def _uncounted(record: SummaryRecord, lang: Lang) -> list[str]:
    uncounted = record.uncounted
    if not uncounted.pairs and not uncounted.case_files:
        return ["", text(lang, "uncounted_title"), "", text(lang, "uncounted_none")]
    body = text(
        lang,
        "uncounted_body",
        pairs=uncounted.pairs,
        files=uncounted.case_files,
        findings=uncounted.findings,
        verdicts=uncounted.verdicts_recorded,
        causes=uncounted.causes_recorded,
    )
    return ["", text(lang, "uncounted_title"), "", body]


def _history(observation: SummaryObservation, lang: Lang) -> str:
    reason = f"/{observation.reason}" if observation.reason is not None else ""
    cause = ""
    if observation.status == "no_longer_present":
        cause = ", " + text(lang, f"cause_{observation.cause}")
    verdict = text(lang, f"verdict_{observation.verdict}")
    imports = ", ".join(observation.imports)
    return f"{observation.pair} `{observation.status}{reason}`{cause}, {verdict} ({imports})"


def _issue_row(issue: SummaryIssue, lang: Lang) -> str:
    cells = (
        dataset_name(issue.dataset, lang),
        f"`{short_key(issue.key)}`",
        text(lang, f"now_{issue.now}"),
        text(lang, f"verdict_{issue.verdict}"),
        text(lang, "unknown") if issue.copies is None else str(issue.copies),
        "; ".join(_history(observation, lang) for observation in issue.observations),
        _refs(issue.related, lang),
    )
    return "| " + " | ".join(cells) + " |"


def _issues(record: SummaryRecord, lang: Lang) -> list[str]:
    lines = ["", text(lang, "issues_title", count=len(record.issues))]
    if record.issues:
        lines += ["", text(lang, "issues_head"), "|---" * 7 + "|"]
        lines += [_issue_row(issue, lang) for issue in record.issues]
    return lines


def _open(record: SummaryRecord, lang: Lang) -> list[str]:
    lines = ["", text(lang, "open_title"), ""]
    if not record.open_items:
        return [*lines, text(lang, "open_none")]
    lines += [
        f"{number}. {_open_text(item, lang)}"
        for number, item in enumerate(record.open_items, start=1)
    ]
    return lines


def summary_markdown(record: SummaryRecord, lang: Lang) -> str:
    """Write the internal summary; it repeats no sample text and no local path."""
    lines = [
        text(lang, "title"),
        "",
        "> " + text(lang, "internal"),
        "",
        text(lang, "answers_title"),
        "",
        *answers(record, lang),
        *_aside(record, lang),
        *_scope(record, lang),
        *pairs_table(record, lang),
        *_datasets(record, lang),
        *_measured(record, lang),
        *_recorded(record, lang),
        *_uncounted(record, lang),
        *_issues(record, lang),
        *_open(record, lang),
        "",
        "---",
        "",
        text(
            lang,
            "footer",
            version=tool_version(lang, record.tool.version, record.tool.installed_from),
            imports=len(record.imports),
        ),
    ]
    return "\n".join(lines) + "\n"


def terminal_summary(record: SummaryRecord, out: str, lang: Lang) -> str:
    """Print the four answers, the set-aside case files and where the files went."""
    wrote = text(lang, "term_wrote", out=out, markdown=MARKDOWN_FILE, json=JSON_FILE)
    rows = set_aside(record, lang)
    aside = [text(lang, "term_aside"), *rows] if rows else []
    return "\n".join([*answers(record, lang), *aside, wrote])
