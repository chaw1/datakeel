# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render where each imported case file stands: its revision pair and whether it counted.

A case file counts only when its two receipts rebuild every machine-written field it holds.
Every other file is listed by reference and folder name with what to do to recover it.
"""

from datakeel.cli.recheck_case_text import Lang
from datakeel.cli.recheck_summary_text import text
from datakeel.delivery.recheck_summary_models import SummaryImport, SummaryPair, SummaryRecord

_DIGEST_PREFIX = 12


def cell(value: str) -> str:
    """Keep a value inside one Markdown table cell."""
    return value.replace("|", "\\|").replace("\n", " ")


def dataset_name(dataset: str | None, lang: Lang) -> str:
    """Show a dataset name, or say that the case named none."""
    return text(lang, "unnamed_dataset") if dataset is None else cell(dataset)


def restored_file(ref: str) -> str:
    """Name the restored copy written beside the summary for one edited case file."""
    return f"restored-{ref}-case.json"


def _revision(label: str | None, revision: str, lang: Lang) -> str:
    name = text(lang, "unnamed_revision") if label is None else cell(label)
    kind, _, digest = revision.rpartition(":")
    prefix = f"{kind}:" if kind else ""
    return f"{name} `{prefix}{digest[:_DIGEST_PREFIX]}`"


def _state(row: SummaryImport, lang: Lang) -> str:
    if row.check == "rebuilt":
        return text(lang, "import_rebuilt")
    sides = "/".join(
        text(lang, f"evidence_{state}") for state in (row.evidence_before, row.evidence_after)
    )
    return text(lang, "import_set_aside", check=row.check, sides=sides)


def _pair_imports(record: SummaryRecord, pair: SummaryPair, lang: Lang) -> str:
    parts: list[str] = []
    for row in record.imports:
        if row.pair != pair.ref:
            continue
        repeat = ", " + text(lang, "repeat") if row.duplicate else ""
        parts.append(f"{row.ref} {cell(row.source)} ({_state(row, lang)}{repeat})")
    return "; ".join(parts)


def pairs_table(record: SummaryRecord, lang: Lang) -> list[str]:
    """List every revision pair with its imports and why it is or is not counted."""
    lines = ["", text(lang, "pairs_title"), "", text(lang, "pairs_head"), "|---" * 8 + "|"]
    for pair in record.pairs:
        before = _revision(pair.before_label, pair.before_revision, lang)
        after = _revision(pair.after_label, pair.after_revision, lang)
        cells = (
            pair.ref,
            dataset_name(pair.dataset, lang),
            text(lang, "pair_revisions", before=before, after=after),
            text(lang, "yes" if pair.counted else "no"),
            text(lang, "yes" if pair.latest else "no"),
            str(pair.findings),
            _pair_imports(record, pair, lang),
            ", ".join(f"`{reason}`" for reason in pair.reasons),
        )
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def set_aside(record: SummaryRecord, lang: Lang) -> list[str]:
    """List each set-aside case file with the fields it differs in and how to recover it."""
    lines: list[str] = []
    for row in record.imports:
        if row.check == "rebuilt":
            continue
        fields = ", ".join(cell(item) for item in row.differs)
        line = text(
            lang,
            "aside_line",
            ref=row.ref,
            source=cell(row.source),
            dataset=dataset_name(row.dataset, lang),
            check=row.check,
            differs=text(lang, "aside_differs", fields=fields) if fields else "",
            what=text(lang, f"open_{row.check}"),
        )
        if row.check == "case_edited":
            line += " " + text(lang, "aside_restored", file=restored_file(row.ref))
        lines.append(f"- {line}")
    return lines
