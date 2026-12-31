# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Summarize several reviewed recheck cases into one internal report and one JSON record.

The command audits no data and runs no recheck. It reads each case.json as people left it and
rebuilds its machine-written part from the two receipts beside it; a case that does not match
is set aside by name, with a restored copy when the receipts allow one, and never counted.
Cases are merged by dataset, revision and finding key. Errors name the case by its position,
never by its path.
"""

import argparse
from pathlib import Path

from pydantic import ValidationError as ModelValidationError
from rich.console import Console

from datakeel import __version__
from datakeel.cli.parsers import CommandGroup
from datakeel.cli.recheck_case_report import CASE_FILE
from datakeel.cli.recheck_case_text import Lang
from datakeel.cli.recheck_summary_cases import restored_file
from datakeel.cli.recheck_summary_report import (
    JSON_FILE,
    MARKDOWN_FILE,
    summary_markdown,
    terminal_summary,
)
from datakeel.core.errors import DatakeelError, ValidationError
from datakeel.delivery.recheck_case import CaseRecord, CaseRevision, installed_from
from datakeel.delivery.recheck_case_check import (
    ReceiptRead,
    check_case,
    invalid_case,
    receipt_evidence,
)
from datakeel.delivery.recheck_summary import summarize
from datakeel.delivery.recheck_summary_models import (
    SummaryInput,
    SummaryInvalid,
    SummaryRecord,
    SummaryTool,
)

_PROBLEMS = 5


def register_parser(commands: CommandGroup) -> None:
    """Register the offline summary of reviewed recheck cases."""
    command = commands.add_parser("recheck-summary")
    command.description = (
        "Merge several reviewed recheck-case folders by dataset, revision and finding; keep "
        "person-confirmed duplicates apart from machine-only findings and list open work."
    )
    command.add_argument(
        "cases",
        nargs="+",
        type=Path,
        metavar="CASE",
        help="a recheck-case folder, or the case.json inside it",
    )
    command.add_argument(
        "--out",
        type=Path,
        required=True,
        metavar="DIR",
        help="a new or empty folder for the summary files; never overwritten",
    )
    command.add_argument(
        "--lang", choices=("en", "zh"), default="en", help="language of the written summary"
    )


def _folder(path: Path) -> Path:
    return path.parent if path.name == CASE_FILE and path.is_file() else path


def _check_out(out: Path, folders: list[Path]) -> None:
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        message = "--out must be a new or empty directory; summaries are never overwritten"
        raise ValidationError(message)
    target = out.resolve()
    if any(target.is_relative_to(folder.resolve()) for folder in folders):
        message = "--out must be outside the case folders"
        raise ValidationError(message)


def _problems(error: ModelValidationError) -> tuple[str, ...]:
    found: set[str] = set()
    for item in error.errors(include_input=False):
        where = ".".join(str(part) for part in item["loc"]) or "document"
        found.add(f"{where} ({item['type']})")
    return tuple(sorted(found)[:_PROBLEMS])


def _receipt(folder: Path, revision: CaseRevision) -> ReceiptRead:
    name = revision.receipt
    if not name or not name.isprintable() or name in {".", ".."} or any(c in name for c in "/\\:"):
        return "invalid_reference", None
    try:
        path = folder / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            return "invalid_reference", None
        data = path.read_bytes()
    except OSError:
        return "missing", None
    return receipt_evidence(data, revision.receipt_sha256), data


def _input(number: int, folder: Path) -> SummaryInput | SummaryInvalid:
    try:
        data = (folder / CASE_FILE).read_bytes()
    except OSError as error:
        message = f"Case {number}: {CASE_FILE} could not be read ({type(error).__name__})"
        raise ValidationError(message) from error
    source = folder.resolve().name
    try:
        case = CaseRecord.model_validate_json(data)
    except ModelValidationError as error:
        return invalid_case(source, data, _problems(error))
    before, after = _receipt(folder, case.before), _receipt(folder, case.after)
    return check_case(source, data, case, before, after)


def _files(record: SummaryRecord, inputs: list[SummaryInput], lang: Lang) -> dict[str, bytes]:
    # A restored copy is a new file beside the summary; no case folder is ever changed.
    restored = {
        (item.source, item.case_sha256): item.case for item in inputs if item.check == "case_edited"
    }
    files = {
        JSON_FILE: (record.model_dump_json(indent=2) + "\n").encode(),
        MARKDOWN_FILE: summary_markdown(record, lang).encode(),
    }
    for row in record.imports:
        if row.check == "case_edited":
            case = restored[row.source, row.case_sha256]
            files[restored_file(row.ref)] = (case.model_dump_json(indent=2) + "\n").encode()
    return files


def _write(out: Path, files: dict[str, bytes]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        with (out / name).open("xb") as stream:
            stream.write(data)


def dispatch(args: argparse.Namespace) -> None:
    """Exit 0 once the summary is written, 2 on input errors; open work is not an error.

    A case.json that cannot be read stops the command; one that is readable but invalid, or
    not backed by its receipts, is set aside in the written summary instead.
    """
    lang: Lang = args.lang
    try:
        folders = [_folder(path) for path in args.cases]
        _check_out(args.out, folders)
        read = [_input(number, folder) for number, folder in enumerate(folders, start=1)]
        inputs = [item for item in read if isinstance(item, SummaryInput)]
        invalid = [item for item in read if isinstance(item, SummaryInvalid)]
        tool = SummaryTool(version=__version__, installed_from=installed_from())
        record = summarize(inputs, tool, invalid)
        _write(args.out, _files(record, inputs, lang))
    except (DatakeelError, OSError) as error:
        detail = str(error) if isinstance(error, DatakeelError) else type(error).__name__
        Console(stderr=True).print(
            f"Recheck summary failed: {detail}", markup=False, highlight=False, soft_wrap=True
        )
        raise SystemExit(2) from error
    Console().print(
        terminal_summary(record, str(args.out), lang),
        markup=False,
        highlight=False,
        soft_wrap=True,
    )
