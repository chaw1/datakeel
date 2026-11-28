# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Immutable counts, scan coverage and distribution statistics for corpus-shift."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from datakeel.core.corpus_shift import MAX_CATEGORIES, MAX_GROUPS, PublicSlug
from datakeel.core.models import BoundaryModel

type Count = Annotated[int, Field(ge=0)]
type Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
type ReviewRef = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
]


class ShiftCell(BoundaryModel):
    """Count distinct IDs and exact-content cluster representatives in one category."""

    category: PublicSlug
    documents: Count
    clusters: Count


class ShiftPopulation(BoundaryModel):
    """Represent one comparable population with one vote per document or content cluster."""

    cells: tuple[ShiftCell, ...] = Field(default=(), max_length=MAX_CATEGORIES)
    independent_clusters: Count = 0

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        """Require mutually exclusive cells and one representative per content cluster."""
        if len({cell.category for cell in self.cells}) != len(self.cells):
            msg = "A population must contain each category at most once"
            raise ValueError(msg)
        if any(cell.clusters > cell.documents for cell in self.cells):
            msg = "Cluster counts cannot exceed document counts"
            raise ValueError(msg)
        if sum(cell.clusters for cell in self.cells) != self.independent_clusters:
            msg = "Representative counts must sum to the number of independent clusters"
            raise ValueError(msg)
        return self


class ShiftGroup(BoundaryModel):
    """Count a public source or one declared source/language/task combination."""

    source: PublicSlug
    language: PublicSlug | None = None
    task: PublicSlug | None = None
    population: ShiftPopulation


class ShiftCount(BoundaryModel):
    """Name a public counter and expose its exact denominator or count."""

    label: PublicSlug
    count: Count


class ShiftRate(ShiftCount):
    """Measure missingness over all documents in the snapshot."""

    denominator: Count
    rate: Probability | None


class ShiftEvidence(BoundaryModel):
    """Partition claims by evidence available in this local unsigned scan."""

    declared: Count
    verified: Literal[0] = 0
    unknown: Count


class ShiftWitness(BoundaryModel):
    """Point to one explicitly shareable UUIDv4 within the private snapshot."""

    source: PublicSlug
    category: PublicSlug
    review_ref: ReviewRef
    language: PublicSlug = "unknown"
    task: PublicSlug = "unknown"


class _Census(BoundaryModel):
    global_population: ShiftPopulation
    groups: tuple[ShiftGroup, ...] = Field(max_length=MAX_GROUPS)
    origins: tuple[ShiftCount, ...]
    domains: tuple[ShiftCount, ...]
    missing: tuple[ShiftCount, ...]
    rows: Count


class ShiftScan(_Census):
    """Keep review candidates private until the two full distributions are compared."""

    scratch_bytes: Count
    witnesses: tuple[ShiftWitness, ...] = Field(exclude=True, repr=False, default=())


class ShiftStatistics(_Census):
    """Freeze denominators, missingness, and evidence status for the published snapshot."""

    documents: Count
    source_evidence: ShiftEvidence
    origin_evidence: ShiftEvidence
    generator_evidence: ShiftEvidence
    missing_rates: tuple[ShiftRate, ...]
    all_unknown_flags: tuple[str, ...]

    @classmethod
    def from_scan(cls, scan: ShiftScan) -> Self:
        """Weight missingness by distinct stable documents within the snapshot."""
        documents = sum(cell.documents for cell in scan.global_population.cells)
        missing = {item.label: item.count for item in scan.missing}

        def evidence(unknown: int) -> ShiftEvidence:
            return ShiftEvidence(declared=documents - unknown, unknown=unknown)

        return cls(
            global_population=scan.global_population,
            groups=scan.groups,
            origins=scan.origins,
            domains=scan.domains,
            missing=scan.missing,
            rows=scan.rows,
            documents=documents,
            source_evidence=evidence(missing["source"]),
            origin_evidence=evidence(missing["origin"]),
            generator_evidence=evidence(missing["generator"]),
            missing_rates=tuple(
                ShiftRate(
                    label=item.label,
                    count=item.count,
                    denominator=documents,
                    rate=item.count / documents if documents else None,
                )
                for item in scan.missing
            ),
            all_unknown_flags=tuple(
                f"all_unknown_{item.label}"
                for item in scan.missing
                if documents and item.count == documents
            ),
        )


class ShiftMetrics(BoundaryModel):
    """Compare two empirical categorical measures on their joint public support."""

    jsd: Probability | None
    reference_effective_categories: float | None
    candidate_effective_categories: float | None
    reference_retained_mass: Probability | None
    disappeared_categories: tuple[PublicSlug, ...]
    disappeared_minority_categories: tuple[PublicSlug, ...]


class ShiftComparison(BoundaryModel):
    """Retain descriptive metrics and state the limits on interpreting both weightings."""

    reference_documents: Count
    candidate_documents: Count
    reference_clusters: Count
    candidate_clusters: Count
    flags: tuple[str, ...]
    by_document: ShiftMetrics
    by_cluster: ShiftMetrics
