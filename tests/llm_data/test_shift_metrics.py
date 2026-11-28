# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Hand-calculated fixtures for the corpus-shift statistical contract."""

import pytest
from pydantic import ValidationError

from datakeel.core.corpus_shift import ShiftFileReceipt
from datakeel.core.corpus_shift_metrics import ShiftCell, ShiftPopulation
from datakeel.quality.corpus_shift import compare_populations


def _population(**counts: int) -> ShiftPopulation:
    return ShiftPopulation(
        cells=tuple(ShiftCell(category=k, documents=v, clusters=v) for k, v in counts.items()),
        independent_clusters=sum(counts.values()),
    )


def test_small_divergence_can_hide_a_lost_minority() -> None:
    """Recover the independent three-class hand calculation and name the missing class."""
    result = compare_populations(_population(a=80, b=15, c=5), _population(a=95, b=5), 30)
    assert not result.flags
    assert result.by_document == result.by_cluster
    metrics = result.by_document
    assert metrics.jsd == pytest.approx(0.048515, abs=1e-6)
    assert metrics.reference_effective_categories == pytest.approx(1.845720, abs=1e-6)
    assert metrics.candidate_effective_categories == pytest.approx(1.219591, abs=1e-6)
    assert metrics.reference_retained_mass == 0.95
    assert metrics.disappeared_categories == metrics.disappeared_minority_categories == ("c",)


def test_equal_proportions_and_disjoint_support() -> None:
    """Distinguish a change in sample volume from a complete support replacement."""
    same = compare_populations(_population(a=9, b=1), _population(b=10, a=90), 1)
    assert (same.by_document.jsd, same.by_document.reference_retained_mass) == (0, 1)
    opposite = compare_populations(_population(a=1, b=0), _population(b=1, a=0), 1)
    assert (opposite.by_document.jsd, opposite.by_document.reference_retained_mass) == (1, 0)
    assert opposite.by_document.disappeared_categories == ("a",)
    assert not opposite.by_document.disappeared_minority_categories


def test_source_reweighting_alone_explains_global_divergence() -> None:
    """Hold both source-conditional distributions fixed and reverse their proportions."""
    global_drift = compare_populations(_population(a=90, b=10), _population(a=10, b=90), 1)
    assert global_drift.by_document.jsd == pytest.approx(0.531004, abs=1e-6)
    for reference, candidate in (
        (_population(a=90), _population(a=10)),
        (_population(b=10), _population(b=90)),
    ):
        assert compare_populations(reference, candidate, 1).by_document.jsd == 0


def test_small_and_empty_denominators_remain_visible() -> None:
    """Return an undefined distance for an empty side and explain sparse domains."""
    left = _population(unknown=10)
    empty = compare_populations(left, ShiftPopulation(), 30)
    assert empty.by_document.jsd is None
    assert empty.by_document.reference_retained_mass is None
    assert empty.by_document.reference_effective_categories == 1
    assert empty.by_document.candidate_effective_categories is None
    assert empty.flags == (
        "insufficient_reference_documents",
        "insufficient_reference_clusters",
        "all_unknown_reference_categories",
        "empty_candidate",
    )
    assert compare_populations(ShiftPopulation(), left, 1).by_document.jsd is None


def test_template_repetition_has_a_separate_weighting() -> None:
    """One content cluster receives one vote however many distinct IDs copy it."""
    copies = ShiftPopulation(
        cells=(
            ShiftCell(category="a", documents=1000, clusters=1),
            ShiftCell(category="b", documents=1, clusters=1),
        ),
        independent_clusters=2,
    )
    measured = compare_populations(_population(a=1, b=1), copies, 30)
    assert measured.by_cluster.jsd == 0
    assert measured.by_document.jsd is not None
    assert measured.by_document.jsd > 0.30
    assert "insufficient_candidate_clusters" in measured.flags
    assert "insufficient_candidate_documents" not in measured.flags


def test_population_rejects_invalid_cluster_counts() -> None:
    """Prevent broken counts and duplicate category rows from changing a denominator."""
    cell = ShiftCell(category="x", documents=1, clusters=1)
    with pytest.raises(ValidationError, match="each category"):
        ShiftPopulation(cells=(cell, cell), independent_clusters=2)
    with pytest.raises(ValidationError, match="sum"):
        ShiftPopulation(cells=(cell,), independent_clusters=2)
    with pytest.raises(ValidationError, match="exceed"):
        ShiftPopulation(cells=(ShiftCell(category="x", documents=1, clusters=2),))


def test_provenance_contract_separates_generator_identity_and_ancestry() -> None:
    """A synthetic origin or a file digest alone does not identify a generator."""
    receipt = ShiftFileReceipt(sha256="f" * 64, format="sft", origin="synthetic")
    assert receipt.generator == "unknown"
    assert receipt.source == "unknown"
    with pytest.raises(ValidationError, match="Extra inputs"):
        ShiftFileReceipt.model_validate({**receipt.model_dump(), "verified": True})
    with pytest.raises(ValidationError, match="frozen"):
        receipt.generator = "known"
