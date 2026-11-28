# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Retained-caption and bridge oracles for the audit's legacy behavior boundary."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from datakeel.core.llm_data_models import TrainingReport, TrainingSource
from datakeel.core.models import FileItem
from datakeel.core.subdocument_models import SubdocumentLedgerRow, SubdocumentRequest
from datakeel.core.training_models import SplitRatios, SplitRequest, TrainingSample
from datakeel.llm_data import analyze_sources, cleaned_filename
from datakeel.llm_data.subdocument import analyze_subdocuments
from datakeel.quality import score_quality
from datakeel.training.leakage import signal_pairs
from datakeel.training.splitting import split_samples

if TYPE_CHECKING:
    from datakeel.quality.models import QualityView


def _source(root: Path, identity: str, rows: list[dict[str, str]]) -> TrainingSource:
    path = root / f"{identity}.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return TrainingSource(file_id=identity, filename=path.name, path=str(path))


def _quality(source: TrainingSource, report: TrainingReport) -> QualityView:
    return score_quality(
        [
            FileItem(
                id=source.file_id,
                filename=source.filename,
                path=source.path,
                sha256=report.source_sha256[source.file_id],
                size=Path(source.path).stat().st_size,
                modality="text",
                metadata={"training_quality": report.model_dump(mode="json"), "label": "caption"},
            )
        ]
    )


def test_complementary_captions_survive_overlap_with_legacy_decisions_and_scores(
    tmp_path: Path,
) -> None:
    """Both descriptions of the same pixels retain their independently annotated facts."""
    image = tmp_path / "signal.ppm"
    image.write_bytes(b"P3\n3 1\n255\n255 0 0   0 0 0   0 255 0\n")
    shared = "The panel displays a traffic signal against a dark background."
    captions = (
        ("Describe the left lamp.", "The first lamp from the left is red."),
        ("Identify the last light.", "The green lamp is on the far right."),
    )
    rows = [
        {"image": image.name, "instruction": prompt, "output": f"{shared}\n\n{fact}"}
        for prompt, fact in captions
    ]
    source = _source(tmp_path, "captions", rows)
    original = Path(source.path).read_bytes()
    decisions = tmp_path / "decisions.jsonl"
    before = analyze_sources((source,), ledger_path=decisions)
    original_decisions = decisions.read_bytes()
    baseline = _quality(source, before)

    audit = analyze_subdocuments((source,), SubdocumentRequest(), tmp_path / "units.jsonl")
    clean = tmp_path / "clean"
    after = analyze_sources((source,), ledger_path=decisions, cleaned_dir=clean)
    assert audit.complete
    assert audit.counts.duplicate_groups == 1
    assert audit.counts.duplicate_occurrences == 2
    assert original == Path(source.path).read_bytes()
    assert decisions.read_bytes() == original_decisions
    assert after.model_dump_json() == before.model_dump_json()
    assert after.issue_counts == {}
    assert [item.decision for item in after.samples] == [
        "keep",
        "keep",
    ]
    retained = (clean / cleaned_filename(source.file_id)).read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in retained] == rows
    assert _quality(source, after) == baseline
    assert {name: value.score for name, value in baseline.dimensions.items()} == dict.fromkeys(
        ("completeness", "consistency", "uniqueness", "annotation", "distribution"), 100
    )


def test_existing_training_golden_keeps_defects_and_nonperfect_scores(tmp_path: Path) -> None:
    """Exercise the same physical records as the public 46-training-quality golden case."""
    path = tmp_path / "generated-training.jsonl"
    record = '{"instruction":"Explain reusable local fixtures","output":"They isolate tests."}'
    path.write_text(f"{record}\n{record}\ninvalid-json\n", encoding="utf-8")
    source = TrainingSource(file_id=path.name, filename=path.name, path=str(path))
    decisions = tmp_path / "decisions.jsonl"
    baseline = analyze_sources((source,), ledger_path=decisions)
    original = decisions.read_bytes()
    old_scores = _quality(source, baseline)
    sidecar = analyze_subdocuments(
        (source,), SubdocumentRequest(min_unit_chars=5), tmp_path / "units.jsonl"
    )
    observed = analyze_sources((source,), ledger_path=decisions)
    assert not sidecar.complete
    assert sidecar.counts.duplicate_groups == 2
    assert observed.issue_counts == {"exact_duplicate": 1, "format_error": 1}
    assert [sample.decision for sample in observed.samples] == ["keep", "drop", "drop"]
    assert observed.model_dump_json() == baseline.model_dump_json()
    assert original == decisions.read_bytes()
    assert _quality(source, observed).model_dump_json() == old_scores.model_dump_json()
    assert {name: item.score for name, item in old_scores.dimensions.items()} == {
        "completeness": 66.67,
        "consistency": 66.67,
        "uniqueness": 66.67,
        "annotation": 100,
        "distribution": 100,
    }


def test_direct_passage_overlaps_and_indivisible_split_component(tmp_path: Path) -> None:
    """A-B and B-C share separate passages. Only the split co-locates all three images."""
    first = "A rectangular bronze hatch occupies the upper corner of the enclosure."
    second = "A fine white scale is engraved next to the pressure gauge."
    texts = (first, f"{first}\n\n{second}", second)
    sources = tuple(
        _source(tmp_path, letter, [{"text": text}])
        for letter, text in zip("abc", texts, strict=True)
    )
    samples = tuple(
        TrainingSample(
            file=FileItem(id=s.file_id, path=s.path, filename=s.filename, sha256=s.file_id),
            image_hash=image_hash,
        )
        for s, image_hash in zip(sources, (0, 1, 3), strict=True)
    )
    policy = SplitRequest(
        name="image-neighbors",
        image_threshold=1,
        ratios=SplitRatios(train=0.34, val=0.33, test=0.33),
    )
    baseline = split_samples(samples, policy)
    ledger = tmp_path / "bridges.jsonl"
    report = analyze_subdocuments(
        sources, SubdocumentRequest(group_sample_limit=1, witness_limit=1), ledger
    )
    groups: dict[str, set[str]] = defaultdict(set)
    for line in ledger.read_bytes().splitlines():
        evidence = SubdocumentLedgerRow.model_validate_json(line)
        groups[evidence.group_id].add(evidence.witness.file_id)
    assert sorted(sorted(group) for group in groups.values()) == [["a", "b"], ["b", "c"]]
    assert report.counts.cross_source_pairs == 2
    assert len(report.counts.samples) == 1
    assert {(left, right) for left, right, *_ in signal_pairs(samples, policy)} == {(0, 1), (1, 2)}
    assert split_samples(samples, policy) == baseline
    assert [(member.sample_id, member.split) for member in baseline] == [
        ("a", "train"),
        ("b", "train"),
        ("c", "train"),
    ]


def test_single_bridge_keeps_large_exclusion_component_intact() -> None:
    """One measured bridge joins two forty-image groups despite any witness sample cap."""
    samples = tuple(
        TrainingSample(
            file=FileItem(id=f"{side}-{index}", path="fixture", filename=f"{side}-{index}"),
            group=side,
            image_hash=(0 if side == "left" else 1) if index == 0 else None,
        )
        for side in ("left", "right")
        for index in range(40)
    )
    policy = SplitRequest(
        name="large-bridge", ratios=SplitRatios(train=0.6, val=0.4, test=0), image_threshold=1
    )
    assert [
        (left, right) for left, right, kind, *_ in signal_pairs(samples, policy) if kind == "image"
    ] == [(0, 40)]
    members = split_samples(samples, policy)
    assert len(members) == 80
    assert len({m.split for m in members}) == 1
