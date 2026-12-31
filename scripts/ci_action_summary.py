# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Stdlib wording for the GitHub Action: which Datakeel ran and what its exit status means.

Like the rest of the Action runner, this module must run on any Python 3.9+ ``python3``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scripts.ci_action_github import JsonItem

# argparse rejections that mean the selected Datakeel version lacks an option or choice.
_REJECTIONS = ("unrecognized arguments:", "invalid choice:")

_UNSUPPORTED_ADVICE = (
    "The selected Datakeel version does not support these inputs. Inputs such as `baseline`, "
    "`fail-on-new` and `leakage-only` need a version that has them: set `version` to one, or "
    "use `source: local` with an installed build of this repository. The last line names the "
    "Datakeel that ran."
)

NOT_COMPARABLE_WARNING = (
    "::warning::Datakeel recheck NOT COMPARABLE: nothing was compared with the baseline, so "
    "this is not a pass although the gate exited 0. Set fail-on-new: 'true' to block it.\n"
)


def parse_receipt(stdout: str | bytes) -> dict[str, JsonItem] | None:
    """Decode a complete CLI JSON object, rejecting empty and malformed output."""
    try:
        payload: JsonItem = json.loads(stdout)
    except (ValueError, RecursionError):
        return None
    return payload if isinstance(payload, dict) and payload else None


def exit_status(returncode: int, receipt: dict[str, JsonItem] | None) -> int:
    """Keep exit 1 for a finished gate; a run that never printed its JSON receipt reports 2.

    With ``--json`` every Datakeel gate failure prints a receipt first, so exit 1 without one
    is a setup problem (for example an unavailable version) or a crash, not a data finding.
    """
    if returncode in {0, 1} and receipt is None:
        return 2
    return returncode


def recheck_state(receipt: dict[str, JsonItem] | None) -> str:
    """Classify a receipt's recheck as ``comparable`` or ``not-comparable``; ``""`` without one."""
    recheck = receipt.get("recheck") if receipt is not None else None
    if not isinstance(recheck, dict):
        return ""
    return "comparable" if recheck.get("comparable") is True else "not-comparable"


def unsupported_note(stdout: str, stderr: str) -> str | None:
    """Explain an argparse rejection: the selected Datakeel lacks an option or choice."""
    if stdout.strip():
        return None
    for line in stderr.splitlines():
        if any(marker in line for marker in _REJECTIONS):
            rejected = line.strip().replace("`", "'")
            return f"- Error: `{rejected}`\n\n{_UNSUPPORTED_ADVICE}\n"
    return None


def cli_note(source: str, version: str) -> str:
    """Name the requested Datakeel: a pinned or newest PyPI release, or the job's own copy."""
    if source == "local":
        return (
            "Datakeel CLI: the copy already installed in this job (`source: local`); the Action "
            "did not choose its version. A build of this repository may contain unreleased "
            "changes under a published version number."
        )
    if version == "latest":
        return (
            "Datakeel CLI: newest release on PyPI when this job ran (not pinned; set `version` "
            "to pin a published release)."
        )
    return f"Datakeel CLI: published PyPI release `datakeel=={version}` (pinned by `version`)."


def with_cli_note(markdown: str, source: str, version: str) -> str:
    """End a report with the line naming the Datakeel CLI the Action requested."""
    return f"{markdown.rstrip()}\n\n---\n\n{cli_note(source, version)}\n"
