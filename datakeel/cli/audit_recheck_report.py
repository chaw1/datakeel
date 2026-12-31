# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render the baseline comparison section of the audit Markdown report without content."""

from datakeel.delivery.audit_models import FindingLocation, RecheckItem, RecheckReport

_ITEM_LIMIT = 20
_LOCATION_LIMIT = 4
_KEY_PREFIX = 12
_TITLES = (
    ("still_present", "Still present"),
    ("no_longer_present", "No longer present"),
    ("new", "New"),
    ("not_comparable", "Not comparable"),
)


def short_key(key: str) -> str:
    """Shorten each fingerprint of a finding key for display; JSON keeps the full key."""
    rule, *parts = key.split(":")
    return ":".join((rule, *(part[:_KEY_PREFIX] for part in parts)))


def _where(locations: tuple[FindingLocation, ...]) -> str:
    if not locations:
        return "no copy in a split"
    shown = ", ".join(f"{item.id} ({item.split})" for item in locations[:_LOCATION_LIMIT])
    hidden = len(locations) - _LOCATION_LIMIT
    return shown + (f", +{hidden} more" if hidden > 0 else "")


def _item_lines(item: RecheckItem) -> list[str]:
    reason = f" [{item.reason}]" if item.reason is not None else ""
    lines = [f"- `{short_key(item.key)}`{reason}: {item.note}"]
    if item.status != "new":
        lines.append(f"  - Before: {_where(item.locations_before)}")
    lines.append(f"  - Now: {_where(item.locations_now)}")
    if item.related_keys:
        related = ", ".join(f"`{short_key(key)}`" for key in item.related_keys)
        lines.append(f"  - Related: {related}")
    lines.append(f"  - Next: {item.next_step}")
    return lines


def _inventory(recheck: RecheckReport, sample_count: int) -> str:
    if recheck.inventory == "same":
        return f"same samples and splits as the baseline ({sample_count} samples)"
    if recheck.inventory == "different":
        before = recheck.baseline_sample_count
        return f"changed since the baseline ({before} samples before, {sample_count} now)"
    return f"unknown; the baseline has no inventory ({sample_count} samples now)"


def recheck_lines(recheck: RecheckReport, sample_count: int) -> list[str]:
    """List the comparison result, its reasons and every finding grouped by status."""
    summary = recheck.summary
    lines = ["", "## Compared with baseline", ""]
    if recheck.comparable:
        lines.append(
            f"Result: still present {summary.still_present} · no longer present "
            f"{summary.no_longer_present} · new {summary.new}"
        )
    else:
        lines.extend(["Result: NOT COMPARABLE. Nothing was compared; this is not a pass.", ""])
        lines.extend(f"- `{reason.code}`: {reason.detail}" for reason in recheck.reasons)
        lines.append("")
    lines.append(f"Inventory: {_inventory(recheck, sample_count)}")
    lines.append(f"Next: {recheck.next_step}")
    for status, title in _TITLES:
        items = [item for item in recheck.items if item.status == status]
        if not items:
            continue
        lines.extend(["", f"### {title} ({len(items)})", ""])
        for item in items[:_ITEM_LIMIT]:
            lines.extend(_item_lines(item))
        if len(items) > _ITEM_LIMIT:
            lines.append(f"- ... {len(items) - _ITEM_LIMIT} more in the JSON report (`--json`)")
    return lines
