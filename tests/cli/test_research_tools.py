# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise research commands with generated file inputs through the public CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from hashlib import sha256
from typing import TYPE_CHECKING, Never

import pytest

from datakeel import cli
from datakeel.core.annotation_prediction_models import PredictionRankingReport
from datakeel.core.document_interchange_models import HybridChunk, NormalizedDocumentProjection
from datakeel.core.routing_calibration_models import ConformalTable, EvaluationReport, IsotonicTable
from datakeel.storage.database import Database

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

type RunCli = Callable[..., str]


@pytest.fixture
def run_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Iterator[RunCli]:
    """Fail on business setup even when no database file would have been left behind."""
    home = tmp_path / "business-home"
    store = tmp_path / "business.sqlite"
    monkeypatch.setenv("DATAKEEL_HOME", str(home))
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", f"sqlite:///{store}")

    def unexpected(*_args: object, **_kwargs: object) -> Never:
        pytest.fail("Offline CLI reached business database or application setup")

    monkeypatch.setattr(Database, "__init__", unexpected)
    for name in ("get_settings", "load_config", "configure_logging"):
        monkeypatch.setattr(cli, name, unexpected)

    def run(*arguments: str, invalid: bool = False) -> str:
        monkeypatch.setattr(sys, "argv", ["datakeel", *arguments])
        if invalid:
            with pytest.raises(SystemExit) as error:
                cli.main()
            assert error.value.code == 2
            output = capsys.readouterr()
            assert not output.out
            assert output.err.strip()
            assert "Traceback" not in output.err
            return output.err
        cli.main()
        output = capsys.readouterr()
        assert not output.err
        return output.out

    yield run
    assert not home.exists()
    assert not store.exists()


def _write(path: Path, value: object) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _predictions() -> dict[str, object]:
    targets: list[dict[str, str]] = []
    rows: list[dict[str, object]] = []
    for i, p1 in enumerate((0.125, 0.125, 0.875, 0.75, 0.75, 0.75, 1.0)):
        sample_id = f"sample-{i}"
        target = {
            "sample_id": sample_id,
            "group": "batch-a",
            "observed_label": "yes" if 3 <= i < 6 else "no",
            "content_revision": sha256(sample_id.encode()).hexdigest(),
        }
        targets.append(target)
        rows.append(
            {
                **target,
                "p1": p1,
                "content_revision": "f" * 64 if i == 6 else target["content_revision"],
                "training_group": "batch-a",
                "predictor_digest": "a" * 64,
                "provenance": "out_of_fold",
                "fold_id": f"fold-{i % 2}",
            }
        )
    return {
        "artifact": {
            "schema_version": "1",
            "class_order": ["no", "yes"],
            "predictor_scope": "group_specific",
            "rows": rows,
        },
        "snapshot": {"samples": targets},
    }


def _edges() -> list[dict[str, object]]:
    return [
        {"source_id": "b", "target_id": "c", "kind": "text", "score": 0.8},
        {"source_id": "a", "target_id": "b", "kind": "dhash", "score": 0.9},
    ]


def _layout() -> dict[str, object]:
    return {
        "schema_version": "1",
        "source_id": "scan",
        "pages": [{"page_no": 1, "width": 50, "height": 80}],
        "blocks": [
            {
                "block_id": "intro",
                "kind": "paragraph",
                "bbox": {"left": 0, "top": 0, "right": 10, "bottom": 12},
                "page_no": 1,
                "text": "Cafe\u0301 茶",
            }
        ],
    }


def _routing() -> dict[str, object]:
    replay = {
        "context": {
            "tiers": [{"model": "small", "draws": 1}, {"model": "large", "draws": 1}],
            "revision": "generated-v1",
            "vocabulary": ["sort", "NONE"],
        },
        "tiers": [
            {
                "prediction": "sort",
                "samples": ["sort"],
                "cost": "0.25",
                "signal": {"mode": "feature_score", "score": 0.125},
            },
            {"prediction": "sort", "samples": ["sort"], "cost": "2"},
        ],
    }
    row = {"truth": "sort", "replay": replay}
    return {
        "calibration": [{**row, "family": f"fit-{i}"} for i in range(4)],
        "evaluation": [{**row, "family": "held-out"}],
        "as_of": "2026-01-01T00:00:00Z",
        "expires_at": "2026-01-02T00:00:00Z",
    }


def test_module_startup_is_offline_before_parser_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh interpreter can import the CLI and finish without creating a home or catalog."""
    source = _write(tmp_path / "edges.json", _edges())
    home = tmp_path / "home"
    store = tmp_path / "business.sqlite"
    monkeypatch.setenv("DATAKEEL_HOME", str(home))
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", f"sqlite:///{store}")
    monkeypatch.setenv("DATAKEEL_MODEL_ROUTING_FILE", str(tmp_path / "absent-routing.yaml"))
    result = subprocess.run(  # noqa: S603  # Local interpreter and a generated input.
        [sys.executable, "-m", "datakeel.cli", "audit-review-batches", str(source), "--json"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert json.loads(result.stdout)["projection"]["review_pair_count"] == 3
    assert not home.exists()
    assert not store.exists()


def test_label_top_k_preserves_full_cohort_diagnostics(tmp_path: Path, run_cli: RunCli) -> None:
    """A stale high score stays excluded and limiting display preserves the fitted thresholds."""
    source = _write(tmp_path / "predictions.json", _predictions())
    report = PredictionRankingReport.model_validate_json(
        run_cli("audit-labels", str(source), "--top-k", "1", "--json")
    )
    (suspect,) = report.ranked
    assert (suspect.row.sample_id, suspect.suspicion, suspect.threshold_conflict) == (
        "sample-2",
        0.875,
        True,
    )
    (group,) = report.groups
    assert (group.mode, group.negative_count, group.positive_count) == ("group_oof", 3, 3)
    assert (group.negative_threshold, group.positive_threshold) == (0.375, 0.75)
    assert [item.reason for item in report.excluded] == ["stale_revision"]


def test_batch_cap_and_caption_witness(tmp_path: Path, run_cli: RunCli) -> None:
    """A bridge stays out of the capped batch and caption coverage requires a surviving witness."""
    source = _write(tmp_path / "edges.json", _edges())
    identical = {"caption": "orange", "pixel_sha256": "b" * 64}
    captions = _write(
        tmp_path / "captions.json",
        {
            "retained": [{"asset_id": "a", **identical}],
            "removed": [{"asset_id": "b", **identical}, {"asset_id": "c", "caption": "peel"}],
        },
    )
    result = json.loads(
        run_cli(
            "audit-review-batches",
            str(source),
            "--max-cluster",
            "2",
            "--captions",
            str(captions),
            "--json",
        )
    )
    projection = result["projection"]
    assert [item["asset_ids"] for item in projection["batches"]] == [["a", "b"], ["c"]]
    (bridge,) = projection["skipped_bridges"]
    assert (bridge["edge"]["source_id"], bridge["source_size"], bridge["target_size"]) == (
        "b",
        2,
        1,
    )
    findings = result["captions"]["findings"]
    assert [(item["status"], item["retained_id"]) for item in findings] == [
        ("redundant", "a"),
        ("unresolved", None),
    ]
    assert result["captions"]["recommend_keep_ids"] == ["c"]
    default = json.loads(run_cli("audit-review-batches", str(source), "--json"))
    assert default["captions"] is None
    assert default["projection"]["max_cluster_size"] == 8


def test_chunk_hashes_and_source_spans(tmp_path: Path, run_cli: RunCli) -> None:
    """The file digest covers original bytes while NFC offsets recover every bounded chunk."""
    source = _write(tmp_path / "layout.json", _layout())
    result = json.loads(
        run_cli("chunk-document", str(source), "--max-chars", "3", "--max-tokens", "3", "--json")
    )
    projection = NormalizedDocumentProjection.model_validate(result["projection"])
    chunks = [HybridChunk.model_validate(item) for item in result["chunks"]]
    assert projection.raw_bytes_sha256 == sha256(source.read_bytes()).hexdigest()
    expected = "Café 茶"
    assert projection.text == expected
    assert projection.nfc_text_sha256 == sha256(expected.encode()).hexdigest()
    assert [chunk.text for chunk in chunks] == ["Caf", "é ", "茶"]
    for chunk in chunks:
        assert chunk.raw_bytes_sha256 == projection.raw_bytes_sha256
        assert chunk.nfc_text_sha256 == projection.nfc_text_sha256
        assert chunk.page_numbers == (1,)
        assert chunk.text == "".join(expected[s.start : s.end] for s in chunk.source_spans)
        assert chunk.token_estimate <= 3


@pytest.mark.parametrize(
    ("options", "rank", "accepted", "cost"),
    [((), 5, False, "2.25"), (("--alpha", "0.4"), 4, True, "0.25")],
)
def test_calibration_finite_rank_changes_abstention_and_cost(
    tmp_path: Path,
    run_cli: RunCli,
    options: tuple[str, ...],
    rank: int,
    *,
    accepted: bool,
    cost: str,
) -> None:
    """The default sample is too small and pays both tiers; a finite cutoff permits early exit."""
    source = _write(tmp_path / "observations.json", _routing())
    result = json.loads(run_cli("calibrate-routing", str(source), *options, "--json"))
    isotonic = IsotonicTable.model_validate(result["isotonic"])
    assert (isotonic.endpoints, isotonic.rates) == ((0.125,), (0,))
    conformal = ConformalTable.model_validate(result["conformal"])
    assert [(t.n, t.rank, t.cutoff) for t in conformal.thresholds] == [
        (4, rank, 0 if accepted else None)
    ] * 2
    evaluation = EvaluationReport.model_validate(result["evaluation"])
    assert evaluation.samples == 1
    assert evaluation.accepted == int(accepted)
    assert evaluation.abstention_rate == float(not accepted)
    assert evaluation.expected_cost == Decimal(cost)


@pytest.mark.parametrize(
    ("command", "fixture", "summary"),
    [
        ("audit-labels", _predictions, "ranked"),
        ("audit-review-batches", _edges, "batches"),
        ("chunk-document", _layout, "chunks"),
        ("calibrate-routing", _routing, "abstention"),
    ],
)
def test_text_summary_for_each_command(
    command: str, fixture: Callable[[], object], summary: str, tmp_path: Path, run_cli: RunCli
) -> None:
    """Default output gives a readable result for the same files accepted by machine mode."""
    source = _write(tmp_path / "input.json", fixture())
    output = run_cli(command, str(source))
    assert summary in output.lower()
    assert not output.lstrip().startswith("{")


@pytest.mark.parametrize(
    ("command", "fixture", "options"),
    [
        ("audit-labels", _predictions, ("--top-k", "0")),
        ("audit-review-batches", _edges, ("--max-cluster", "-1")),
        ("chunk-document", _layout, ("--max-tokens", "0")),
        ("calibrate-routing", _routing, ("--alpha", "NaN")),
    ],
)
def test_invalid_budget_has_usage_exit(
    command: str,
    fixture: Callable[[], object],
    options: tuple[str, ...],
    tmp_path: Path,
    run_cli: RunCli,
) -> None:
    """Invalid numerical arguments fail cleanly even when the input document is otherwise valid."""
    source = _write(tmp_path / "input.json", fixture())
    run_cli(command, str(source), *options, "--json", invalid=True)


@pytest.mark.parametrize(
    "command", ["audit-labels", "audit-review-batches", "chunk-document", "calibrate-routing"]
)
def test_invalid_input_has_usage_exit(command: str, tmp_path: Path, run_cli: RunCli) -> None:
    """Unreadable, malformed and structurally invalid files fail without a partial report."""
    source = tmp_path / "input.json"
    run_cli(command, str(source), "--json", invalid=True)
    source.write_bytes(b'{"unclosed":')
    run_cli(command, str(source), "--json", invalid=True)
    _write(source, {"unexpected": True})
    run_cli(command, str(source), "--json", invalid=True)


def test_calibration_rejects_fit_families_in_holdout(tmp_path: Path, run_cli: RunCli) -> None:
    """The CLI must preserve family separation when evaluating model quality and costs."""
    value = _routing()
    source = _write(tmp_path / "overlap.json", {**value, "evaluation": value["calibration"]})
    error = run_cli("calibrate-routing", str(source), "--json", invalid=True)
    assert "disjoint" in error.lower() or "overlap" in error.lower()
