# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render a recheck case as a supplier return note, a local checklist and a terminal summary.

Only the return note is meant to leave the receiving team. It names findings by 12-character
fingerprint prefixes and by the supplier's own file names and line numbers; it never holds
sample text, absolute paths, full fingerprints or reviewer judgements.
"""

from datakeel.cli.audit_recheck_report import short_key
from datakeel.cli.recheck_case_text import Lang, has_text, text, tool_version
from datakeel.delivery.audit_models import (
    FindingLocation,
    RecheckItem,
    RecheckReason,
    RecheckReport,
)
from datakeel.delivery.recheck_case import CaseRecord, CaseRevision

BEFORE_RECEIPT = "receipt-before.json"
AFTER_RECEIPT = "receipt-after.json"
CASE_FILE = "case.json"
CHECKLIST_FILE = "review-checklist.md"
NOTE_FILE = "return-note.md"
_NOTE_LOCATIONS = 6
_CHECKLIST_LOCATIONS = 10
_DIGEST_PREFIX = 12
_SETTINGS = frozenset(
    {
        "fingerprint_version_differs",
        "signals_differ",
        "image_threshold_differs",
        "text_threshold_differs",
    }
)


def _where(locations: tuple[FindingLocation, ...], lang: Lang, limit: int) -> str:
    if not locations:
        return text(lang, "no_copy")
    shown = ", ".join(f"{item.id} ({item.split})" for item in locations[:limit])
    hidden = len(locations) - limit
    return shown + (", " + text(lang, "more", count=hidden) if hidden > 0 else "")


def _refs(keys: tuple[str, ...]) -> str:
    return ", ".join(f"`{short_key(key)}`" for key in keys)


def _heading(item: RecheckItem, lang: Lang) -> str:
    rule_key = f"rule_{item.rule}"
    rule = text(lang, rule_key) if has_text(rule_key) else item.rule
    status = text(lang, f"status_{item.status}")
    return f"`{short_key(item.key)}` · {status} · {rule}"


def _reason(reason: RecheckReason, lang: Lang) -> str:
    key = "reason_settings" if reason.code in _SETTINGS else f"reason_{reason.code}"
    sentence = text(lang, key, detail=reason.detail) if has_text(key) else reason.detail
    return f"- `{reason.code}`: {sentence}"


def _count(revision: CaseRevision, lang: Lang) -> str:
    if revision.sample_count is None:
        return text(lang, "unknown")
    parts = [f"{name} {count}" for name, count in sorted((revision.splits or {}).items())]
    if revision.unassigned_count:
        parts.append(text(lang, "unassigned", count=revision.unassigned_count))
    if not parts:
        return str(revision.sample_count)
    return f"{revision.sample_count} ({', '.join(parts)})"


def _version(case: CaseRecord, lang: Lang) -> str:
    return tool_version(lang, case.tool.version, case.tool.installed_from)


def _scope(case: CaseRecord, lang: Lang) -> str:
    checks, unknown = case.after.checks, text(lang, "unknown")
    if checks is None:
        return text(
            lang,
            "checked",
            signals=unknown,
            version=_version(case, lang),
            fingerprint=unknown,
            image=unknown,
            text=unknown,
        )
    return text(
        lang,
        "checked",
        signals=", ".join(checks.signals),
        version=_version(case, lang),
        fingerprint=checks.fingerprint_version,
        image=checks.image_threshold,
        text=checks.text_threshold,
    )


def result_line(case: CaseRecord, lang: Lang) -> str:
    """State the comparison result, or refuse one when the receipts are not comparable."""
    if not case.comparable:
        return text(lang, "refused")
    summary = case.summary
    return text(
        lang,
        "result",
        still=summary.still_present,
        gone=summary.no_longer_present,
        new=summary.new,
    )


def _note_header(case: CaseRecord, lang: Lang) -> list[str]:
    unnamed = text(lang, "unnamed")
    labels = {"after": case.after.label or unnamed, "before": case.before.label or unnamed}
    inventory = text(lang, f"inventory_{case.inventory}")
    samples = text(
        lang,
        "samples",
        before=_count(case.before, lang),
        after=_count(case.after, lang),
        inventory=inventory,
    )
    return [
        text(lang, "note_title"),
        "",
        "- " + text(lang, "delivery", **labels),
        "- " + _scope(case, lang),
        "- " + samples,
        "",
        f"**{result_line(case, lang)}**",
    ]


def _fix_lines(item: RecheckItem, lang: Lang) -> list[str]:
    lines = [
        f"- {_heading(item, lang)}",
        f"  - {text(lang, 'now')}: {_where(item.locations_now, lang, _NOTE_LOCATIONS)}",
    ]
    if item.related_keys and item.status == "new":
        lines.append("  - " + text(lang, "related_new", refs=_refs(item.related_keys)))
    elif item.related_keys:
        lines.append(f"  - {text(lang, 'related')}: {_refs(item.related_keys)}")
    return lines


def _absence(item: RecheckItem, lang: Lang) -> str:
    splits = ", ".join(item.splits_now)
    if item.reason == "single_split":
        where = _where(item.locations_now, lang, _NOTE_LOCATIONS)
        return text(lang, "absent_single_split", split=splits, where=where)
    if item.reason == "not_matched":
        return text(lang, "absent_not_matched", splits=splits)
    return text(lang, "absent_content_absent")


def _confirm_lines(item: RecheckItem, lang: Lang) -> list[str]:
    lines = [
        f"- {_heading(item, lang)}",
        f"  - {text(lang, 'before')}: {_where(item.locations_before, lang, _NOTE_LOCATIONS)}",
        f"  - {_absence(item, lang)}",
    ]
    if item.related_keys:
        lines.append("  - " + text(lang, "related_gone", refs=_refs(item.related_keys)))
    return lines


def _note_findings(recheck: RecheckReport, lang: Lang) -> list[str]:
    if not recheck.items:
        return ["", text(lang, "none_found")]
    fix = sorted(
        (item for item in recheck.items if item.status in {"still_present", "new"}),
        key=lambda item: item.status != "still_present",
    )
    gone = [item for item in recheck.items if item.status == "no_longer_present"]
    lines: list[str] = []
    if fix:
        lines += ["", text(lang, "fix_title", count=len(fix)), "", text(lang, "fix_intro"), ""]
        for item in fix:
            lines += _fix_lines(item, lang)
    if gone:
        lines += ["", text(lang, "confirm_title", count=len(gone)), ""]
        for item in gone:
            lines += _confirm_lines(item, lang)
    return lines


def return_note(case: CaseRecord, recheck: RecheckReport, lang: Lang) -> str:
    """Write the note for the supplier: what to fix, what to confirm, and what is not claimed."""
    lines = _note_header(case, lang)
    if recheck.comparable:
        lines += _note_findings(recheck, lang)
    else:
        lines += ["", text(lang, "why_title"), ""]
        lines += [_reason(reason, lang) for reason in recheck.reasons]
        lines += ["", text(lang, "refused_next")]
    lines += ["", text(lang, "open_title"), "", text(lang, "open_body"), "", "---", ""]
    lines.append(text(lang, "footer"))
    # Only an index install guarantees the supplier can get the same options by version number.
    reproduce = (
        "reproduce_package_index"
        if case.tool.installed_from == "package_index"
        else "reproduce_source"
    )
    lines += ["", text(lang, reproduce, version=case.tool.version)]
    return "\n".join(lines) + "\n"


def _side(revision: CaseRevision, side: str, lang: Lang) -> str:
    return "- " + text(
        lang,
        "side",
        side=text(lang, side),
        label=revision.label or text(lang, "unnamed"),
        receipt=revision.receipt,
        digest=revision.receipt_sha256[:_DIGEST_PREFIX],
        source=text(lang, f"source_{revision.source}"),
    )


def _check_hint(item: RecheckItem, lang: Lang) -> str:
    return text(lang, f"check_{item.status if item.reason is None else item.reason}")


def _check_lines(number: int, item: RecheckItem, lang: Lang) -> list[str]:
    reason = f" · `{item.reason}`" if item.reason is not None else ""
    lines = ["", f"### {number}. {_heading(item, lang)}{reason}", ""]
    if item.status != "new":
        where = _where(item.locations_before, lang, _CHECKLIST_LOCATIONS)
        lines.append(f"- {text(lang, 'before')}: {where}")
    where = _where(item.locations_now, lang, _CHECKLIST_LOCATIONS)
    lines.append(f"- {text(lang, 'now')}: {where}")
    if item.related_keys:
        lines.append(f"- {text(lang, 'related')}: {_refs(item.related_keys)}")
    lines.append("- " + _check_hint(item, lang))
    lines.append("- " + text(lang, "record_line", key=item.key))
    return lines


def _measured_lines(case: CaseRecord, lang: Lang) -> list[str]:
    lines = ["", text(lang, "measured_title"), ""]
    measured = case.measured
    if measured is None:
        lines.append(text(lang, "measured_none"))
    else:
        lines.append(
            text(
                lang,
                "measured_counts",
                baseline=measured.baseline_findings,
                still=measured.still_present,
                gone=measured.no_longer_present,
                single=measured.single_split,
                absent=measured.content_absent,
                unmatched=measured.not_matched,
                new=measured.new,
            )
        )
        lines.append(
            text(lang, "measured_related", related=measured.no_longer_present_with_related_new)
        )
    lines.append(text(lang, "measured_open"))
    return lines


def _cause_lines(case: CaseRecord, lang: Lang) -> list[str]:
    gone = [finding for finding in case.findings if finding.status == "no_longer_present"]
    if not gone:
        return []
    recorded = sum(finding.cause != "unknown" for finding in gone)
    return [text(lang, "record_causes", recorded=recorded, total=len(gone))]


def review_checklist(case: CaseRecord, recheck: RecheckReport, lang: Lang) -> str:
    """Write the internal checklist of judgements a person records in case.json."""
    recorded = sum(finding.verdict != "unknown" for finding in case.findings)
    lines = [
        text(lang, "list_title"),
        "",
        "> " + text(lang, "list_internal"),
        "",
        _side(case.before, "side_before", lang),
        _side(case.after, "side_after", lang),
        "- " + text(lang, "tool", version=_version(case, lang), format=case.tool.format_option),
        "",
        text(lang, "record_title"),
        "",
        text(lang, "record_intro"),
        "",
        text(lang, "record_coverage_before"),
        text(lang, "record_coverage_after"),
        text(lang, "record_fix_note"),
        text(lang, "record_verdicts", recorded=recorded, total=len(case.findings)),
        *_cause_lines(case, lang),
    ]
    if not recheck.comparable:
        lines += ["", text(lang, "not_comparable_title"), ""]
        lines += [_reason(reason, lang) for reason in recheck.reasons]
    lines += ["", text(lang, "findings_title", count=len(recheck.items))]
    for number, item in enumerate(recheck.items, start=1):
        lines += _check_lines(number, item, lang)
    lines += _measured_lines(case, lang)
    return "\n".join(lines) + "\n"


def terminal_summary(case: CaseRecord, out: str, lang: Lang) -> str:
    """Tell the person which written file may be sent and which stays internal."""
    files = (
        (NOTE_FILE, "term_send"),
        (CHECKLIST_FILE, "term_keep"),
        (CASE_FILE, "term_case"),
        (AFTER_RECEIPT, "term_next"),
        (BEFORE_RECEIPT, "term_keep"),
    )
    first = result_line(case, lang) if case.comparable else text(lang, "term_refused")
    lines = [first]
    if case.comparable:
        lines.append(text(lang, "term_not_pass"))
    lines.append(text(lang, "term_wrote", out=out))
    lines += [f"  {name}: {text(lang, purpose)}" for name, purpose in files]
    lines.append(text(lang, "term_unknown", total=len(case.findings)))
    return "\n".join(lines)
