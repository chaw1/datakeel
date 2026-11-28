# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Pure descriptive statistics for two finite histograms over public categories."""

from math import exp, fsum, log, log2
from typing import Literal

from datakeel.core.corpus_shift_metrics import ShiftComparison, ShiftMetrics, ShiftPopulation

# A bucket carrying at most one twentieth of reference mass counts as a minority.
_MINORITY_DENOMINATOR = 20


def is_minority(count: int, total: int) -> bool:
    """Return whether an observed class has at most five percent of reference mass."""
    return count > 0 and count * _MINORITY_DENOMINATOR <= total


def _counts(
    population: ShiftPopulation, weighting: Literal["documents", "clusters"]
) -> dict[str, int]:
    return {
        cell.category: cell.documents if weighting == "documents" else cell.clusters
        for cell in population.cells
    }


def _effective_count(counts: dict[str, int], total: int) -> float | None:
    if not total:
        return None
    probabilities = (count / total for count in counts.values() if count)
    return exp(-fsum(p * log(p) for p in probabilities))


def _contribution(p: float, q: float) -> float:
    midpoint = (p + q) / 2
    return ((p * log2(p / midpoint) if p else 0.0) + (q * log2(q / midpoint) if q else 0.0)) / 2


def _metrics(reference: dict[str, int], candidate: dict[str, int]) -> ShiftMetrics:
    left, right = sum(reference.values()), sum(candidate.values())
    disappeared = tuple(sorted(k for k, n in reference.items() if n and not candidate.get(k)))
    jsd: float | None = None
    retained: float | None = None
    if left and right:
        divergences = (
            _contribution(reference.get(key, 0) / left, candidate.get(key, 0) / right)
            for key in sorted(reference.keys() | candidate.keys())
        )
        jsd = min(1.0, max(0.0, fsum(divergences)))
        retained = sum(n for k, n in reference.items() if candidate.get(k)) / left
    return ShiftMetrics(
        jsd=jsd,
        reference_effective_categories=_effective_count(reference, left),
        candidate_effective_categories=_effective_count(candidate, right),
        reference_retained_mass=retained,
        disappeared_categories=disappeared,
        disappeared_minority_categories=tuple(
            k for k in disappeared if is_minority(reference[k], left)
        ),
    )


def _flags(
    counts: dict[str, int], clusters: int, side: Literal["reference", "candidate"], minimum: int
) -> list[str]:
    total = sum(counts.values())
    if not total:
        return [f"empty_{side}"]
    flags: list[str] = []
    if total < minimum:
        flags.append(f"insufficient_{side}_documents")
    if clusters < minimum:
        flags.append(f"insufficient_{side}_clusters")
    if counts.get("unknown") == total:
        flags.append(f"all_unknown_{side}_categories")
    if counts.get("overflow") == total:
        flags.append(f"all_overflow_{side}_categories")
    return flags


def compare_populations(
    reference: ShiftPopulation, candidate: ShiftPopulation, min_documents: int
) -> ShiftComparison:
    """Measure both empirical histograms and annotate empty or undersupported sides.

    All losses remain visible even when a whole stratum falls out of the candidate.
    Divergence and coverage need two nonempty denominators. The effective count needs
    only a single nonempty denominator, so each side can be reported independently.
    """
    if min_documents < 1:
        msg = "Minimum independent document count must be positive"
        raise ValueError(msg)
    left, right = _counts(reference, "documents"), _counts(candidate, "documents")
    return ShiftComparison(
        reference_documents=sum(left.values()),
        candidate_documents=sum(right.values()),
        reference_clusters=reference.independent_clusters,
        candidate_clusters=candidate.independent_clusters,
        flags=tuple(
            _flags(left, reference.independent_clusters, "reference", min_documents)
            + _flags(right, candidate.independent_clusters, "candidate", min_documents)
        ),
        by_document=_metrics(left, right),
        by_cluster=_metrics(_counts(reference, "clusters"), _counts(candidate, "clusters")),
    )
