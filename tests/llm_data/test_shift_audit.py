# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Independent synthetic oracles for weighted snapshots, strata, privacy and missing evidence."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from datakeel.core.corpus_shift import ShiftConfig
from datakeel.llm_data.shift_audit import analyze_shift
from datakeel.llm_data.shift_manifest import load_manifest
from datakeel.llm_data.shift_scan import scan_snapshot
from tests.llm_data.test_shift_inputs import file_sha256, instruction, manifest, shard

if TYPE_CHECKING:
    from pathlib import Path


def test_rare_loss_survives_small_global_jsd(tmp_path: Path) -> None:
    """Surface the five disappeared records even though the aggregate divergence is small."""
    paths = []
    for name, labels in (
        ("reference", ["common"] * 80 + ["less"] * 15 + ["rare"] * 5),
        ("candidate", ["common"] * 95 + ["less"] * 5),
    ):
        entry = shard(
            tmp_path / f"{name}.jsonl",
            (instruction(i, category) for i, category in enumerate(labels)),
            origin="synthetic",
        )
        metadata = {"parent_sha256": file_sha256(paths[0])} if paths else {}
        paths.append(manifest(tmp_path / f"{name}.json", [entry], generation=name, **metadata))
    report = analyze_shift(*paths, ShiftConfig(witness_limit=2))
    stats = report.global_comparison.by_document
    assert stats.jsd == pytest.approx(0.048515, abs=1e-6)
    assert stats.reference_effective_categories == pytest.approx(1.845720, abs=1e-6)
    assert stats.candidate_effective_categories == pytest.approx(1.219591, abs=1e-6)
    assert stats.reference_retained_mass == 0.95
    assert "rare" in stats.disappeared_minority_categories
    assert report.lineage.parent_status == "matches_reference"
    assert report.reference.receipt.manifest_sha256 == file_sha256(paths[0])
    assert report.reference.statistics.origin_evidence.verified == 0
    assert report.reference.statistics.origin_evidence.declared == 100
    assert report.reference.statistics.generator_evidence.unknown == 100
    assert report.reference.statistics.generator_evidence.verified == 0
    assert 1 <= len(report.witnesses) <= 2
    rare_refs = {instruction(i)["review_ref"] for i in range(95, 100)}
    assert any(str(w.review_ref) in rare_refs and w.category == "rare" for w in report.witnesses)


def test_source_mix_global_difference_with_zero_within_source_jsd(tmp_path: Path) -> None:
    """Swapping source weights can move the global result without any within-source shift."""
    paths = []
    for name, east, west in (("original", 90, 10), ("next", 10, 90)):
        files = [
            shard(
                tmp_path / f"{name}-{source}.jsonl",
                (instruction(i + offset, label) for i in range(count)),
                source=source,
                language="en",
                task="reading",
            )
            for source, count, label, offset in (
                ("east", east, "common", 0),
                ("west", west, "less", 100),
            )
        ]
        paths.append(manifest(tmp_path / f"{name}.json", files))
    report = analyze_shift(*paths, ShiftConfig(min_documents=10))
    assert report.global_comparison.by_document.jsd == pytest.approx(0.531004, abs=1e-6)
    assert {(g.source, g.comparison.by_document.jsd) for g in report.groups} == {
        ("east", 0),
        ("west", 0),
    }
    assert report.global_comparison.reference_documents == 100


def test_exact_templates_reduce_independent_support(tmp_path: Path) -> None:
    """Thirty unique logical IDs sharing one template have just one independent cluster."""
    rows = [{**instruction(i), "instruction": "same template", "output": "same"} for i in range(30)]
    entry = shard(tmp_path / "repeated.jsonl", [*rows, rows[0]])
    path = manifest(tmp_path / "ref.json", [entry])
    report = analyze_shift(path, path, ShiftConfig())
    assert report.reference.statistics.rows == 31
    assert report.global_comparison.reference_documents == 30
    assert report.reference.statistics.origin_evidence.unknown == 30
    assert report.reference.statistics.origin_evidence.declared == 0
    assert "all_unknown_origin" in report.reference.statistics.all_unknown_flags
    missing = {counter.label: counter for counter in report.reference.statistics.missing_rates}
    assert missing["origin"].denominator == 30
    assert missing["origin"].rate == 1.0
    assert report.global_comparison.reference_clusters == 1
    assert report.global_comparison.flags
    assert report.global_comparison.by_cluster.reference_effective_categories == 1


def test_repartitioned_snapshots_preserve_statistics_and_witnesses(tmp_path: Path) -> None:
    """Permute physical order and partitioning while keeping stable identities and coverage."""
    reference = [instruction(i, "rare" if i >= 38 else "common") for i in range(40)]
    reference.append(dict(reference[0]))
    candidate = [{**row, "category": "common"} for row in reference]
    runs = []
    for name, reverse in (("forward", False), ("reverse", True)):
        paths = []
        for side, data in (("ref", reference), ("new", candidate)):
            groups = [data[1::2][::-1], data[::2][::-1]] if reverse else [data[:5], data[5:]]
            files = [
                shard(tmp_path / f"{name}-{side}-{i}.jsonl", rows) for i, rows in enumerate(groups)
            ]
            paths.append(manifest(tmp_path / f"{name}-{side}.json", files))
        runs.append(analyze_shift(*paths, ShiftConfig()))
    first, shuffled = runs
    assert first.global_comparison == shuffled.global_comparison
    assert first.groups == shuffled.groups
    assert first.reference.statistics == shuffled.reference.statistics
    assert first.candidate.statistics == shuffled.candidate.statistics
    assert first.witnesses == shuffled.witnesses
    assert first.reference.receipt.manifest_sha256 != shuffled.reference.receipt.manifest_sha256


def test_empty_baseline_unknown_metadata_and_lineage(tmp_path: Path) -> None:
    """Missing denominators and missing or contradictory ancestry have distinct outcomes."""
    ref = manifest(tmp_path / "empty.json", [shard(tmp_path / "empty.jsonl", [])], policy="append")
    row = instruction(1)
    del row["category"]
    file = shard(tmp_path / "new.jsonl", [row])
    del file["source"]
    new = manifest(tmp_path / "new.json", [file], policy="replace")
    report = analyze_shift(ref, new, ShiftConfig())
    assert report.global_comparison.by_document.jsd is None
    assert report.global_comparison.by_document.reference_effective_categories is None
    assert report.global_comparison.by_document.reference_retained_mass is None
    assert report.global_comparison.flags
    assert report.candidate.receipt.generation == "unknown"
    assert report.candidate.statistics.origin_evidence.unknown == 1
    assert report.candidate.statistics.source_evidence.unknown == 1
    assert report.candidate.statistics.all_unknown_flags
    assert report.lineage.parent_status == "missing_parent"
    assert report.lineage.policy_status == "changed"
    manifest(new, [file], parent_sha256="c" * 64)
    assert analyze_shift(ref, new, ShiftConfig()).lineage.parent_status == "different_parent"


def test_three_formats_have_disjoint_text_domains(tmp_path: Path) -> None:
    """Count shared preference context once and retain codepoint counts for both answers."""
    turns = [{"role": "system", "content": "角色"}, {"role": "user", "content": "提问"}]
    first = {
        "id": "sft",
        "messages": [*turns, {"role": "assistant", "content": "回答"}],
    }
    second = {"id": "ins", "instruction": "instruction", "input": "context", "output": "✅"}
    third = {
        "id": "pref",
        "chosen": [*turns, {"role": "assistant", "content": "yes"}],
        "rejected": [*turns, {"role": "assistant", "content": "never"}],
    }
    files = [
        shard(tmp_path / f"{kind}.jsonl", [row], record_format=kind, category="file-default")
        for kind, row in (("sft", first), ("instruction", second), ("preference", third))
    ]
    path = manifest(tmp_path / "all.json", files)
    snapshot = analyze_shift(path, path, ShiftConfig()).reference.statistics
    assert snapshot.rows == 3
    assert {c.category: c.documents for c in snapshot.global_population.cells} == {
        "file-default": 3
    }
    domains = {counter.label: counter.count for counter in snapshot.domains}
    assert domains["sft_messages"] == 3
    assert domains["sft_text_characters"] == len("角色\n提问\n回答")
    assert domains["instruction_documents"] == domains["instruction_outputs"] == 1
    assert domains["instruction_prompt_characters"] == len("instruction\ncontext")
    assert domains["instruction_output_characters"] == 1
    assert domains["preference_pairs"] == domains["preference_prompts"] == 1
    assert domains["preference_chosen"] == domains["preference_rejected"] == 1
    assert domains["preference_prompt_characters"] == len("角色\n提问")
    assert domains["preference_chosen_characters"] == 3
    assert domains["preference_rejected_characters"] == 5


def test_row_labels_outside_public_vocabulary_are_private(tmp_path: Path) -> None:
    """Collapse arbitrary unapproved labels into overflow without echoing them in output."""
    private_label = "example private label"
    files = [
        shard(tmp_path / "labels.jsonl", [instruction(1, private_label), instruction(2, "unknown")])
    ]
    path = manifest(tmp_path / "labels.json", files)
    report = analyze_shift(path, path, ShiftConfig())
    counts = {c.category: c.documents for c in report.reference.statistics.global_population.cells}
    assert counts == {"overflow": 1, "unknown": 1}
    assert private_label not in report.model_dump_json()


def test_without_authorized_review_ids_emits_no_witness(tmp_path: Path) -> None:
    """A disappeared minority cannot turn private IDs or short text hashes into public links."""
    row = instruction(3, "rare")
    del row["review_ref"]
    ref = manifest(tmp_path / "ref.json", [shard(tmp_path / "ref.jsonl", [row])])
    new = manifest(
        tmp_path / "new.json", [shard(tmp_path / "new.jsonl", [{**row, "category": "less"}])]
    )
    report = analyze_shift(ref, new, ShiftConfig())
    assert report.global_comparison.by_document.jsd == 1
    assert not report.witnesses


def test_mixing_template_counts_can_change_only_document_weighting(tmp_path: Path) -> None:
    """Template replication changes raw empirical mass while the two cluster counts stay equal."""
    paths = []
    for name, copies in (("initial", 1), ("repeated", 40)):
        rows = [
            {**instruction(i), "instruction": "first", "output": "fixed"} for i in range(copies)
        ]
        rows.append(instruction(100, "less"))
        files = [shard(tmp_path / f"{name}.jsonl", rows)]
        paths.append(manifest(tmp_path / f"{name}.json", files))
    comparison = analyze_shift(*paths, ShiftConfig()).global_comparison
    assert comparison.reference_clusters == comparison.candidate_clusters == 2
    assert comparison.by_document.jsd > 0.1
    assert comparison.by_cluster.jsd == 0
    assert "insufficient_candidate_clusters" in comparison.flags
    assert "insufficient_candidate_documents" not in comparison.flags


def test_opposing_language_changes_cancel_in_source_aggregate(tmp_path: Path) -> None:
    """Maintain source/language/task cells even when their parent source and global JSD are zero."""
    paths = []
    for name, labels in (("ref", ("common", "rare")), ("new", ("rare", "common"))):
        files = [
            shard(
                tmp_path / f"{name}-{lang}.jsonl",
                [instruction(i, label)],
                source="same-source",
                language=lang,
                task="reading",
            )
            for i, (lang, label) in enumerate(zip(("en", "zh"), labels, strict=True))
        ]
        paths.append(manifest(tmp_path / f"{name}.json", files))
    report = analyze_shift(*paths, ShiftConfig())
    assert report.global_comparison.by_document.jsd == 0
    assert {(g.language, g.task, g.comparison.by_document.jsd) for g in report.groups} == {
        (None, None, 0),
        ("en", "reading", 1),
        ("zh", "reading", 1),
    }
    assert report.witnesses
    assert all(w.scope == "source_language_task" and w.task == "reading" for w in report.witnesses)
    assert {w.language for w in report.witnesses} == {"en", "zh"}


def test_message_annotations_cannot_inflate_independent_sft_clusters(tmp_path: Path) -> None:
    """Repeated prompts and answers stay one cluster even when collectors attach per-turn IDs."""
    rows = [
        {
            "id": f"copy-{index}",
            "messages": [
                {"role": "user", "content": "same prompt", "collector_id": f"turn-{index}"},
                {"role": "assistant", "content": "same answer", "timestamp": index},
            ],
        }
        for index in range(30)
    ]
    file = shard(tmp_path / "sft.jsonl", rows, record_format="sft")
    path = manifest(tmp_path / "sft.json", [file])
    result = analyze_shift(path, path, ShiftConfig()).global_comparison
    assert result.reference_documents == 30
    assert result.reference_clusters == 1
    assert "insufficient_reference_clusters" in result.flags


def test_unknown_origin_stays_explicit_when_other_sources_declare_human(tmp_path: Path) -> None:
    """Report unsigned declarations and undeclared lineage separately in mixed corpora."""
    declared = shard(tmp_path / "human.jsonl", [instruction(0)], origin="human", source="east")
    unknown = shard(
        tmp_path / "unknown.jsonl", [instruction(1)], source="west", generator="generator-release"
    )
    path = manifest(tmp_path / "claims.json", [declared, unknown])
    snapshot = analyze_shift(path, path, ShiftConfig()).reference.statistics
    assert {c.label: c.count for c in snapshot.origins} == {"human": 1, "unknown": 1}
    assert snapshot.origin_evidence.model_dump() == {"declared": 1, "verified": 0, "unknown": 1}
    assert snapshot.source_evidence.model_dump() == {"declared": 2, "verified": 0, "unknown": 0}
    assert snapshot.generator_evidence.model_dump() == {"declared": 1, "verified": 0, "unknown": 1}
    assert "all_unknown_origin" not in snapshot.all_unknown_flags


def test_snapshot_contract_rejects_in_place_change(tmp_path: Path) -> None:
    """Freeze parsed manifest fields and each nested file declaration."""
    path = manifest(tmp_path / "frozen.json", [shard(tmp_path / "frozen.jsonl", [instruction(0)])])
    snapshot = load_manifest(path).manifest
    with pytest.raises(ValidationError, match="frozen"):
        snapshot.generation = "later"
    with pytest.raises(ValidationError, match="frozen"):
        snapshot.files[0].origin = "human"
    with pytest.raises(ValidationError, match="extra"):
        ShiftConfig.model_validate({"approve": True})


def test_shared_cluster_has_a_separate_representative_in_each_source(tmp_path: Path) -> None:
    """Choose the smallest stable ID in each scope regardless of source traversal order."""
    east_row = {**instruction(1, "rare"), "id": "a"}
    west_row = {**east_row, "id": "b", "category": "common"}
    del east_row["review_ref"]
    del west_row["review_ref"]
    east = shard(tmp_path / "east.jsonl", [east_row], source="east")
    west = shard(tmp_path / "west.jsonl", [west_row], source="west")
    ref = manifest(tmp_path / "west-first.json", [west, east])
    new = manifest(tmp_path / "east-first.json", [east, west])
    report = analyze_shift(ref, new, ShiftConfig())
    assert report.global_comparison.reference_documents == 2
    assert report.global_comparison.reference_clusters == 1
    assert report.global_comparison.by_cluster.jsd == 0
    for side in (report.reference, report.candidate):
        cells = side.statistics.global_population.cells
        assert {c.category: c.clusters for c in cells} == {"common": 0, "rare": 1}
        assert {
            (g.source, c.category, c.clusters)
            for g in side.statistics.groups
            if g.language is None
            for c in g.population.cells
        } == {("east", "rare", 1), ("west", "common", 1)}


def test_replaced_input_identity_fails_even_when_digest_still_matches(tmp_path: Path) -> None:
    """A pathname swapped after manifest validation cannot select an unapproved physical file."""
    source = tmp_path / "input.jsonl"
    entry = shard(source, [instruction(1)])
    path = manifest(tmp_path / "manifest.json", [entry])
    selected = load_manifest(path)
    replacement = tmp_path / "replacement.jsonl"
    replacement.write_bytes(source.read_bytes())
    replacement.replace(source)
    with pytest.raises(ValueError, match="selected regular file"):
        scan_snapshot(selected.manifest, selected.selections, ShiftConfig())
