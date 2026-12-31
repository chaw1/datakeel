# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Merge measured leakage pairs into content-keyed findings and digest the batch inventory."""

import hashlib
from collections import defaultdict
from collections.abc import Iterable

from datakeel.core.models import BoundaryModel
from datakeel.core.training_models import LeakageKind, LeakagePair, LeakageReport, SplitName
from datakeel.delivery.audit_models import (
    AuditChecks,
    AuditEntry,
    AuditFinding,
    AuditInventory,
    FindingLocation,
    FindingRule,
    LeakageCoverage,
)

# Bump only when dHash, simhash or text normalization change; receipts then stop comparing.
FINGERPRINT_VERSION = 1
GROUP_RULE = "leakage.group"
_RULES: dict[LeakageKind, FindingRule] = {
    "exact": "leakage.exact",
    "image": "leakage.image",
    "text": "leakage.text",
    "group": "leakage.group",
}


def group_digest(value: str) -> str:
    """Identify a group key by its SHA-256 so receipts never carry the key itself."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _ordered(locations: Iterable[FindingLocation]) -> tuple[FindingLocation, ...]:
    unique = {(item.id, item.split): item for item in locations}
    return tuple(unique[key] for key in sorted(unique))


def location_splits(locations: Iterable[FindingLocation]) -> tuple[SplitName, ...]:
    """Return the distinct splits of the given copies in a stable order."""
    return tuple(sorted({location.split for location in locations}))


class ContentIndex(BoundaryModel):
    """Locate every split-assigned copy of a content fingerprint or group digest in one batch."""

    content: dict[str, tuple[FindingLocation, ...]]
    groups: dict[str, tuple[FindingLocation, ...]]

    def contains(self, rule: str, fingerprint: str) -> bool:
        """Report whether this batch still holds the fingerprint for the rule's identity space."""
        return fingerprint in (self.groups if rule == GROUP_RULE else self.content)

    def locate(self, rule: str, fingerprints: Iterable[str]) -> tuple[FindingLocation, ...]:
        """List the current copies holding any of the fingerprints."""
        index = self.groups if rule == GROUP_RULE else self.content
        return _ordered(location for value in fingerprints for location in index.get(value, ()))


def content_index(entries: Iterable[AuditEntry]) -> ContentIndex:
    """Index assigned samples by byte SHA-256 and by group digest."""
    content: dict[str, list[FindingLocation]] = defaultdict(list)
    groups: dict[str, list[FindingLocation]] = defaultdict(list)
    for entry in entries:
        if entry.split is None:
            continue
        location = FindingLocation(id=entry.file.id, split=entry.split)
        if entry.file.sha256:
            content[entry.file.sha256].append(location)
        if entry.group:
            groups[group_digest(entry.group)].append(location)
    return ContentIndex(
        content={key: _ordered(values) for key, values in content.items()},
        groups={key: _ordered(values) for key, values in groups.items()},
    )


def _fingerprints(pair: LeakagePair, entries: dict[str, AuditEntry]) -> tuple[str, ...] | None:
    left, right = entries[pair.left_id], entries[pair.right_id]
    if pair.kind == "group":
        return (group_digest(left.group or ""),)
    if left.file.sha256 == right.file.sha256:
        # A near-duplicate signal between identical bytes is already an exact finding.
        return (left.file.sha256,) if pair.kind == "exact" else None
    return tuple(sorted((left.file.sha256, right.file.sha256)))


def audit_findings(
    report: LeakageReport, entries: Iterable[AuditEntry], index: ContentIndex
) -> tuple[AuditFinding, ...]:
    """Merge pairs into one finding per content key and list every copy of that content."""
    by_id = {entry.file.id: entry for entry in entries}
    keyed: dict[str, tuple[FindingRule, tuple[str, ...]]] = {}
    for pair in report.pairs:
        fingerprints = _fingerprints(pair, by_id)
        if fingerprints is None:
            continue
        rule = _RULES[pair.kind]
        keyed[":".join((rule, *fingerprints))] = (rule, fingerprints)
    findings: list[AuditFinding] = []
    for key, (rule, fingerprints) in sorted(keyed.items()):
        locations = index.locate(rule, fingerprints)
        findings.append(
            AuditFinding(
                key=key,
                rule=rule,
                content=fingerprints,
                splits=location_splits(locations),
                locations=locations,
            )
        )
    return tuple(findings)


def audit_inventory(entries: tuple[AuditEntry, ...]) -> AuditInventory:
    """Digest content and split assignment only, so renames and reordering keep the digest."""
    lines = sorted(f"{entry.split or ''}\t{entry.file.sha256}\n" for entry in entries)
    digest = hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()
    return AuditInventory(sample_count=len(entries), digest=digest)


def audit_checks(
    report: LeakageReport, image_threshold: int, text_threshold: int, coverage: LeakageCoverage
) -> AuditChecks:
    """Describe the checked scope that a later recheck must match."""
    return AuditChecks(
        fingerprint_version=FINGERPRINT_VERSION,
        signals=report.checked_signals,
        image_threshold=image_threshold,
        text_threshold=text_threshold,
        coverage=coverage,
    )
