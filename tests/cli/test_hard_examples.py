# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run the offline region-selection experiment through the public argument parser."""

from __future__ import annotations

import hmac
import json
import socket
import sys
from typing import TYPE_CHECKING, Never, Protocol

import pytest

from datakeel import cli
from datakeel.cli.blind_reviews import blind_template
from datakeel.core.hard_example_models import (
    HardExampleEvaluation,
    HardExampleReport,
    HardExampleRequest,
    HardExampleReviews,
)
from datakeel.core.prelabel_replay_models import CandidateReplay
from datakeel.core.production_candidates import RevisionCandidates
from datakeel.core.vector_models import vector_hash
from datakeel.storage.database import Database

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


class Run(Protocol):
    """Call the public CLI and inspect only the output channel appropriate to its exit code."""

    def __call__(self, *args: str | Path, invalid: bool = False) -> str:
        """Run one offline command."""
        ...


@pytest.fixture
def run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> Iterator[Run]:
    """Reject database initialization, application configuration and network access."""
    home = tmp_path / "business-home"
    monkeypatch.setenv("DATAKEEL_HOME", str(home))

    def unexpected(*_args: object, **_kwargs: object) -> Never:
        pytest.fail("Offline selection reached network or application setup")

    monkeypatch.setattr(Database, "__init__", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    for key in ("get_settings", "load_config", "configure_logging"):
        monkeypatch.setattr(cli, key, unexpected)

    def invoke(*args: str | Path, invalid: bool = False) -> str:
        monkeypatch.setattr(sys, "argv", ["datakeel", "hard-examples", *map(str, args)])
        if invalid:
            with pytest.raises(SystemExit) as error:
                cli.main()
            output = capsys.readouterr()
            assert error.value.code == 2
            assert not output.out
            assert output.err
            assert "Traceback" not in output.err
            return output.err
        cli.main()
        output = capsys.readouterr()
        assert not output.err
        return output.out

    yield invoke
    assert not home.exists()


def _save(path: Path, data: str) -> Path:
    path.write_text(data, encoding="utf-8")
    return path


@pytest.fixture
def inputs(tmp_path: Path, run: Run) -> tuple[Path, Path, Path]:
    """Freeze the public example documents with exactly the documented commands."""
    request = _save(tmp_path / "request.json", run("example", "request"))
    report = _save(tmp_path / "selection.json", run("select", request, "--json"))
    reviews = _save(tmp_path / "reviews.json", run("example", "reviews"))
    return request, report, reviews


def test_demo_matches_separate_selection_and_reviews(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """The one-command demo exercises all four real policies using disclosed synthetic inputs."""
    request, frozen, reviews = inputs
    sample = HardExampleRequest.model_validate_json(request.read_bytes())
    answers = HardExampleReviews.model_validate_json(reviews.read_bytes())
    report = HardExampleReport.model_validate_json(frozen.read_bytes())
    metrics = HardExampleEvaluation.model_validate_json(run("evaluate", *inputs, "--json"))
    demo = json.loads(run("demo", "--json"))
    assert demo["fixture"] == "synthetic-wheat-v1"
    assert demo["encoder_quality"] == "not_tested"
    assert demo["selection"] == report.model_dump(mode="json")
    assert demo["evaluation"] == metrics.model_dump(mode="json")
    assert sample.digest() == report.request_digest
    assert answers.selection_digest == report.selection_digest == metrics.selection_digest
    assert (report.eligible_groups, report.eligible_regions, report.shortfall) == (7, 7, 0)
    assert {item.region_id for item in report.exclusions} == {f"crop-{i:02}" for i in range(5)}
    assert all(len(group.picks) == sample.budget == 3 for group in report.strategies)
    assert '"vector"' not in frozen.read_text()
    assert '"error_id"' not in frozen.read_text()
    scores = {item.strategy: item for item in metrics.strategies}
    assert set(scores) == {"random", "risk", "similarity", "diverse"}
    assert scores["similarity"].confirmed_errors == 2
    assert scores["similarity"].independent_errors == 1
    assert scores["diverse"].confirmed_errors == 3
    assert scores["diverse"].independent_errors == 2
    assert all(
        item.review_ms == 36_000 and item.cost_nanos == 300_000_000 for item in scores.values()
    )


def test_default_text_exposes_review_counts_and_fixture_limits(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """Human-readable results have the same identities and counts as the JSON reports."""
    demo = run("demo")
    assert "Synthetic" in demo
    assert "Encoder quality untested" in demo
    selection = run("select", inputs[0])
    assert "Budget per strategy 3" in selection
    assert "'crop-05', 'crop-06', 'crop-07'" in selection
    evaluation = run("evaluate", *inputs)
    assert "Independent" in evaluation
    assert "300000000" in evaluation
    assert selection in demo
    assert evaluation in demo


def test_review_template_deduplicates_without_strategy_or_verdict_leakage(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """Only the blinded union and revision pins are shared with reviewers."""
    request, frozen, reviews = inputs
    report = HardExampleReport.model_validate_json(frozen.read_bytes())
    output = run("template", request, frozen)
    assert output == run("template", request, frozen)
    form = json.loads(output)
    assert set(form) == {"schema_version", "selection_digest", "rows"}
    assert form["selection_digest"] == report.selection_digest
    expected = {
        (pick.region_id, pick.content_revision)
        for ranking in report.strategies
        for pick in ranking.picks
    }
    assert len(form["rows"]) == len(expected) < 4 * report.budget
    assert {(row["region_id"], row["content_revision"]) for row in form["rows"]} == expected
    for row in form["rows"]:
        assert set(row) == {"region_id", "content_revision", "error_id", "review_ms", "cost_nanos"}
        assert row["error_id"] == ""
        assert row["review_ms"] is None
        assert row["cost_nanos"] is None
        row.update(review_ms=500, cost_nanos=0)
    _save(reviews, json.dumps(form))
    run("evaluate", *inputs, invalid=True)
    for row in form["rows"]:
        row["error_id"] = None
    _save(reviews, json.dumps(form))
    result = HardExampleEvaluation.model_validate_json(run("evaluate", *inputs, "--json"))
    assert all(item.independent_errors == 0 for item in result.strategies)


def test_pack_slots_rejoin_the_replayed_selection_without_relying_on_row_order(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """Different transport orders reproduce the same per-region results and review digest."""
    _, frozen, reviews = inputs
    expected = run("evaluate", *inputs, "--json")
    report = HardExampleReport.model_validate_json(frozen.read_bytes())
    template, identifiers = blind_template(report)
    assert (template, identifiers) == blind_template(report)
    by_id = {
        row.region_id: row
        for row in HardExampleReviews.model_validate_json(reviews.read_bytes()).rows
    }
    assert set(identifiers) == by_id.keys()
    assert [row.slot for row in template.rows] == sorted(row.slot for row in template.rows)
    form = json.loads(template.model_dump_json())
    for slot, key in zip(form["rows"], identifiers, strict=True):
        answer = by_id[key]
        # Guessing region names and the public seal cannot reproduce the private ordering.
        message = (
            b"datakeel.blind-1\0"
            + bytes.fromhex(report.selection_digest)
            + bytes.fromhex(answer.content_revision)
            + key.encode()
        )
        derived = hmac.digest(bytes.fromhex(report.request_digest), message, "sha256").hex()
        assert slot["slot"] == derived
        slot.update(
            error_id=answer.error_id, review_ms=answer.review_ms, cost_nanos=answer.cost_nanos
        )
    form["rows"].reverse()
    _save(reviews, json.dumps(form))
    assert run("evaluate", *inputs, "--json") == expected


def test_anonymous_answers_require_one_slot_per_review_and_the_exact_seal(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """Reject forged, missing, duplicated and unknown slots even with believable answers."""
    _, frozen, reviews = inputs
    report = HardExampleReport.model_validate_json(frozen.read_bytes())
    template, _ = blind_template(report)
    form = json.loads(template.model_dump_json())
    rows = form["rows"]
    for slot in rows:
        slot.update(error_id=None, review_ms=1, cost_nanos=0)
    _save(reviews, json.dumps(form))
    run("evaluate", *inputs)
    for override in (
        {"schema_version": "1"},
        {"schema_version": "blind-2"},
        {"selection_digest": "0" * 64},
        {"rows": rows[:-1]},
        {"rows": [rows[1], *rows[1:]]},
        {"rows": [*rows, rows[0]]},
        {"rows": [{**rows[0], "slot": "f" * 64}, *rows[1:]]},
        {"request_digest": "do-not-echo"},
    ):
        _save(reviews, json.dumps({**form, **override}))
        assert "do-not-echo" not in run("evaluate", *inputs, invalid=True)


def test_blind_download_reuses_strict_review_fields_and_redacts_invalid_data(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """No placeholder, hidden source field or invalid time, cost or ID may reach scoring."""
    _, frozen, reviews = inputs
    template, _ = blind_template(HardExampleReport.model_validate_json(frozen.read_bytes()))
    _save(reviews, template.model_dump_json())
    run("evaluate", *inputs, invalid=True)
    form = json.loads(template.model_dump_json())
    for row in form["rows"]:
        row.update(error_id=None, review_ms=1, cost_nanos=0)
    first = form["rows"][0]
    for change in (
        {"region_id": "do-not-echo"},
        {"content_revision": "do-not-echo"},
        {"error_id": ""},
        {"error_id": "do-not-echo test"},
        {"error_id": "x" * 201},
        {"review_ms": False},
        {"review_ms": 0},
        {"review_ms": 86_400_001},
        {"cost_nanos": -1},
        {"cost_nanos": "12"},
        {"cost_nanos": 10**13 + 1},
    ):
        form["rows"][0] = {**first, **change}
        _save(reviews, json.dumps(form))
        assert "do-not-echo" not in run("evaluate", *inputs, invalid=True)


def test_replay_rejects_resealed_modified_score_before_opening_reviews(
    run: Run, tmp_path: Path, inputs: tuple[Path, Path, Path]
) -> None:
    """A self-consistent checksum alone cannot replace replaying the original coordinates."""
    request, frozen, _ = inputs
    data = json.loads(frozen.read_bytes())
    data["strategies"][0]["picks"][0]["score"] = 0.01
    del data["selection_digest"]
    data["selection_digest"] = vector_hash(data)
    _save(frozen, json.dumps(data))
    HardExampleReport.model_validate_json(frozen.read_bytes())
    assert "replay" in run("template", request, frozen, invalid=True)
    assert "replay" in run("evaluate", request, frozen, tmp_path / "absent", invalid=True)


def test_request_order_is_irrelevant_but_excluded_rows_are_frozen(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """Keep the run reproducible even when the transport reorders regions."""
    request, frozen, _ = inputs
    data = json.loads(request.read_bytes())
    data["rows"].reverse()
    _save(request, json.dumps(data))
    assert run("select", request, "--json") == frozen.read_text()
    data["rows"][-1]["risk_score"] = 0.125
    _save(request, json.dumps(data))
    assert "replay" in run("evaluate", *inputs, invalid=True)


def test_empty_eligible_pool_preserves_budget_shortfall_and_undefined_rates(
    run: Run, tmp_path: Path
) -> None:
    """All non-seeds are protected, so no human outcomes or cost assumptions are needed."""
    source = json.loads(run("example", "request"))
    source["rows"] = source["rows"][:5]
    request = _save(tmp_path / "request.json", json.dumps(source))
    frozen = _save(tmp_path / "selection.json", run("select", request, "--json"))
    assert "shortfall 3" in run("select", request)
    form = _save(tmp_path / "reviews.json", run("template", request, frozen))
    assert json.loads(form.read_bytes())["rows"] == []
    result = HardExampleEvaluation.model_validate_json(
        run("evaluate", request, frozen, form, "--json")
    )
    assert all(item.reviewed == 0 for item in result.strategies)
    assert all(item.errors_per_hour is None for item in result.strategies)
    assert all(item.cost_per_error_nanos is None for item in result.strategies)


def test_cross_experiment_missing_and_mismatched_reviews_fail_closed(
    run: Run, inputs: tuple[Path, Path, Path]
) -> None:
    """Never silently drop an unmatched observation, stale revision or an incorrect digest."""
    reviews = inputs[2]
    data = json.loads(reviews.read_bytes())
    _save(reviews, json.dumps({**data, "selection_digest": "a" * 64}))
    run("evaluate", *inputs, invalid=True)
    _save(reviews, json.dumps({**data, "rows": data["rows"][1:]}))
    run("evaluate", *inputs, invalid=True)
    data["rows"][0]["content_revision"] = "b" * 64
    _save(reviews, json.dumps(data))
    run("evaluate", *inputs, invalid=True)


@pytest.mark.parametrize("field", ["error_id", "review_ms", "cost_nanos"])
def test_selection_refuses_review_columns(run: Run, tmp_path: Path, field: str) -> None:
    """The truth file cannot leak into a selection, even via a nested unknown field."""
    source = json.loads(run("example", "request"))
    source["rows"][0][field] = "do-not-echo"
    path = _save(tmp_path / "request.json", json.dumps(source))
    error = run("select", path, "--json", invalid=True)
    assert "request" in error
    assert "do-not-echo" not in error


def test_ambiguous_json_missing_and_oversized_files_fail_without_output(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same bounded duplicate-free input boundary applies before any score is emitted."""
    path = tmp_path / "request.json"
    run("select", path, "--json", invalid=True)
    data = run("example", "request")
    _save(path, '{"schema_version":"1",' + data[1:])
    assert "Duplicate" in run("select", path, invalid=True)
    _save(path, data)
    monkeypatch.setattr(cli.hard_examples, "_REQUEST_BYTES", len(data.encode()) - 1)
    assert "byte limit" in run("select", path, invalid=True)


def test_offline_input_read_failure_does_not_expose_local_paths(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """I/O errors stay on stderr and never include the path or payload."""
    path = _save(tmp_path / "private-input.json", run("example", "request"))

    def refuse(*_args: object, **_kwargs: object) -> Never:
        raise PermissionError(path)

    monkeypatch.setattr(type(path), "open", refuse)
    assert "private-input" not in run("select", path, "--json", invalid=True)


def test_replay_preserves_saved_nondefault_policy_and_explicit_null(
    run: Run, tmp_path: Path
) -> None:
    """Partial changes apply to the captured revision with untouched policy fields preserved."""
    source = run("example", "snapshot")
    snap = RevisionCandidates.model_validate_json(source, strict=True)
    path = _save(tmp_path / "snapshot.json", source)
    unchanged = CandidateReplay.model_validate_json(run("replay", path), strict=True)
    assert unchanged.source_digest == snap.pool.digest
    assert unchanged.before == unchanged.after
    assert unchanged.original_policy == unchanged.policy == snap.pool.policy
    assert unchanged.restored == unchanged.removed == ()
    policy = _save(tmp_path / "policy.json", '{"min_confidence":0.4,"containment_threshold":null}')
    result = CandidateReplay.model_validate_json(run("replay", path, "--policy", policy))
    assert result.original_policy == unchanged.policy
    assert result.policy.min_confidence == 0.4
    assert result.policy.containment_threshold is None
    assert result.policy.nms_iou_threshold == 0.72
    assert result.policy.min_box_area == 12
    assert (result.before.counts.kept, result.after.counts.kept) == (1, 3)
    assert {change.suppression.reason for change in result.restored} == {
        "low_confidence",
        "containment_duplicate",
    }
    assert result.removed == ()
    assert path.read_text() == source


def test_replay_reports_changed_boxes_even_if_count_stays_constant(
    run: Run, tmp_path: Path
) -> None:
    """A stricter score can remove one box while disabling the edge check restores another."""
    path = _save(tmp_path / "snapshot.json", run("example", "snapshot"))
    policy = _save(tmp_path / "policy.json", '{"min_confidence":0.9,"exclude_internal_edge":false}')
    result = CandidateReplay.model_validate_json(run("replay", path, "--policy", policy))
    assert result.before.counts.kept == result.after.counts.kept == 1
    assert [change.candidate.candidate_id for change in result.removed] == ["cand-00003"]
    assert [change.candidate.candidate_id for change in result.restored] == ["cand-00002"]
    assert result.removed[0].suppression.reason == "low_confidence"
    assert result.restored[0].suppression.reason == "internal_edge_truncated"


@pytest.mark.parametrize(
    "invalid_policy",
    [
        '{"min_confidence":"do-not-echo"}',
        '{"min_confidence":true}',
        '{"exclude_internal_edge":0}',
        '{"min_confidence":0.7,"min_confidence":0.8}',
        '{"tile_size":128}',
        '{"min_box_area":NaN}',
    ],
)
def test_replay_rejects_invalid_overrides_without_echoing_inputs(
    run: Run, tmp_path: Path, invalid_policy: str
) -> None:
    """The offline policy boundary rejects coercion, geometry changes and invalid JSON."""
    path = _save(tmp_path / "snapshot.json", run("example", "snapshot"))
    policy = _save(tmp_path / "policy.json", invalid_policy)
    error = run("replay", path, "--policy", policy, invalid=True)
    assert "policy" in error
    assert "do-not-echo" not in error


def test_replay_rejects_modified_snapshot_and_resealed_decisions(run: Run, tmp_path: Path) -> None:
    """An edited snapshot must fail before producing a report, even with a fresh checksum."""
    data = json.loads(run("example", "snapshot"))
    pool = data["pool"]
    pool["suppressed"][0]["detail"] = "do-not-echo"
    path = _save(tmp_path / "snapshot.json", json.dumps(data))
    error = run("replay", path, invalid=True)
    assert "snapshot" in error
    assert "do-not-echo" not in error
    del pool["digest"]
    pool["digest"] = vector_hash(pool)
    _save(path, json.dumps(data))
    RevisionCandidates.model_validate_json(path.read_bytes(), strict=True)
    error = run("replay", path, invalid=True)
    assert "do-not-echo" not in error
