# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Replay tiled proposals and compare frozen region-selection policies offline."""

import argparse
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ValidationError
from rich.console import Console

from datakeel.annotation_qa.hard_examples import evaluate_hard_examples, select_hard_examples
from datakeel.cli.blind_reviews import ReviewDocument
from datakeel.cli.parsers import CommandGroup
from datakeel.core.hard_example_models import (
    HardExampleEvaluation,
    HardExampleReport,
    HardExampleRequest,
    HardExampleReview,
    HardExampleReviews,
    HardExampleRow,
)
from datakeel.core.models import BoundaryModel
from datakeel.core.prelabel_replay_models import CandidatePoolEvidence, CandidateReplay
from datakeel.core.prelabel_tiling_models import TilingConfig
from datakeel.core.production_candidates import CandidatePolicyChanges, RevisionCandidates
from datakeel.core.release_evidence_sign_json import AttestationError, parse_document
from datakeel.prelabel import ParsedReply, plan_tiles, replay_candidate_pool
from datakeel.prelabel.parse import Detection
from datakeel.prelabel.tiling import merge_with_candidates

if TYPE_CHECKING:
    from datakeel.core.training_models import SplitName

_REQUEST_BYTES = 128 * 1024 * 1024
_REPORT_BYTES = 16 * 1024 * 1024
_REVIEWS_BYTES = 4 * 1024 * 1024
_SNAPSHOT_BYTES = 8 * 1024 * 1024
_POLICY_BYTES = 16 * 1024


class ReviewSlot(BoundaryModel):
    """Keep every unanswered verdict invalid, including when time and cost are filled in."""

    region_id: str
    content_revision: str
    error_id: Literal[""] = ""
    review_ms: None = None
    cost_nanos: None = None


class ReviewTemplate(BoundaryModel):
    """Give reviewers one row per region, without strategy, risk or similarity columns."""

    schema_version: Literal["1"] = "1"
    selection_digest: str
    rows: tuple[ReviewSlot, ...]


class _Demo(BoundaryModel):
    """Distinguish generated observations from a measurement of an actual model."""

    fixture: Literal["synthetic-wheat-v1"] = "synthetic-wheat-v1"
    encoder_quality: Literal["not_tested"] = "not_tested"
    selection: HardExampleReport
    evaluation: HardExampleEvaluation


def register_parser(commands: CommandGroup) -> None:
    """Register a read-only experiment with distinct selection and evaluation inputs."""
    parser = commands.add_parser("hard-examples")
    parser.description = "Replay tiled predictions or compare region sampling strategies offline."
    actions = parser.add_subparsers(dest="hard_action", required=True)
    demo = actions.add_parser("demo", help="Run a synthetic crop experiment")
    example = actions.add_parser("example", help="Print one synthetic input as JSON")
    example.add_argument("document", choices=("request", "reviews", "snapshot"))
    replay = actions.add_parser("replay", help="Compare tile selection policies and emit JSON")
    replay.add_argument("snapshot", type=Path, help="Exported revision candidate JSON")
    replay.add_argument("--policy", type=Path, help="Partial selection policy changes in JSON")
    select = actions.add_parser("select", help="Freeze strategy picks without review outcomes")
    template = actions.add_parser("template", help="Emit a strategy-blind review form as JSON")
    evaluate = actions.add_parser("evaluate", help="Verify the selection and score the reviews")
    for command in (select, template, evaluate):
        command.add_argument("request", type=Path, help="Request JSON with region vectors")
    for command in (template, evaluate):
        command.add_argument("selection", type=Path, help="Frozen output from select --json")
    evaluate.add_argument("reviews", type=Path, help="Completed JSON form or review pack download")
    for command in (demo, select, evaluate):
        command.add_argument("--json", action="store_true", help="Emit the full JSON report")


def _read[T: BaseModel](path: Path, model: type[T], name: str, limit: int) -> T:
    if not path.is_file():
        message = f"Expected a local {name} file"
        raise ValueError(message)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    try:
        return parse_document(model, raw, limit=limit)
    except AttestationError as error:
        message = f"Invalid {name} JSON. {error}"
        raise ValueError(message) from error


def read_selection(path: Path) -> HardExampleReport:
    """Validate one frozen report before reproducing its selection."""
    return _read(path, HardExampleReport, "selection", _REPORT_BYTES)


def review_template(report: HardExampleReport) -> ReviewTemplate:
    """Order the union by digest to hide the original rank orders."""
    slots = {
        pick.region_id: ReviewSlot(region_id=pick.region_id, content_revision=pick.content_revision)
        for group in report.strategies
        for pick in group.picks
    }
    ordered = sorted(
        slots, key=lambda key: sha256((report.selection_digest + key).encode()).digest()
    )
    return ReviewTemplate(
        selection_digest=report.selection_digest, rows=tuple(slots[key] for key in ordered)
    )


def _demo_request() -> HardExampleRequest:
    encoder = sha256(b"synthetic-wheat-encoder-v1").hexdigest()
    # Each point represents one generated crop. The first five exercise exclusion rules.
    points: tuple[tuple[float, float, float, int, int, SplitName], ...] = (
        # x, y, risk, source group, duplicate group, split
        (1.0, 0.0, 0.0, 0, 0, "train"),
        (1.0, 0.0, 1.0, 0, 1, "train"),
        (1.0, 0.0, 1.0, 2, 2, "test"),
        (1.0, 0.0, 1.0, 3, 2, "train"),
        (1.0, 0.0, 1.0, 4, 4, "val"),
        (0.99, 0.22, 0.22, 5, 5, "train"),
        (0.96, 0.28, 0.41, 6, 6, "train"),
        (0.98, 0.35, 0.66, 7, 7, "train"),
        (0.90, -0.43, 0.32, 8, 8, "train"),
        (0.35, 0.71, 0.92, 9, 9, "train"),
        (0.05, -0.89, 0.83, 10, 10, "train"),
        (-0.98, 0.02, 0.97, 11, 11, "train"),
    )
    rows = tuple(
        HardExampleRow(
            region_id=f"crop-{index:02}",
            sample_id=f"frame-{index:02}",
            content_revision=sha256(f"frame-{index:02}".encode()).hexdigest(),
            encoder_digest=encoder,
            source_group=f"clip-{source:02}",
            duplicate_group=f"group-{duplicate:02}",
            split=split,
            vector=(x, y),
            risk_score=risk,
        )
        for index, (x, y, risk, source, duplicate, split) in enumerate(points)
    )
    return HardExampleRequest(
        schema_version="1",
        dataset_id="synthetic-wheat",
        version_id="v1",
        encoder_digest=encoder,
        confirmed_seed_ids=("crop-00",),
        budget=3,
        random_seed=17,
        rows=rows,
    )


def _demo_reviews(report: HardExampleReport) -> HardExampleReviews:
    # This fixed answer key never enters the selection request or ranking algorithm.
    errors = {
        "crop-05": "miss-01",
        "crop-06": "miss-01",
        "crop-08": "miss-02",
        "crop-10": "miss-03",
    }
    return HardExampleReviews(
        schema_version="1",
        selection_digest=report.selection_digest,
        rows=tuple(
            HardExampleReview(
                region_id=slot.region_id,
                content_revision=slot.content_revision,
                error_id=errors.get(slot.region_id),
                review_ms=12_000,
                cost_nanos=100_000_000,
            )
            for slot in review_template(report).rows
        ),
    )


def _demo_snapshot() -> RevisionCandidates:
    config = TilingConfig(
        tile_size=128,
        overlap=32,
        include_full_image=False,
        min_confidence=0.6,
        min_box_area=12.0,
        nms_iou_threshold=0.72,
    )
    tiles = plan_tiles(224, 128, config)
    left = (
        Detection("wheat", (18, 20, 44, 86), 0.50),
        Detection("wheat", (93, 18, 127, 73), 0.99),
    )
    right = (
        Detection("wheat", (145, 22, 181, 79), 0.85),
        Detection("wheat", (151, 27, 175, 72), 0.79),
    )
    _, selected, raw = merge_with_candidates(
        tiles, [ParsedReply(left, None, None, ()), ParsedReply(right, None, None, ())], config
    )
    return RevisionCandidates(
        task_id="synthetic-task",
        revision_id="synthetic-revision",
        sample_id="synthetic-frame",
        model_name="synthetic-wheat",
        model_version="v1",
        pool=CandidatePoolEvidence.capture(config, tiles, raw, selected),
    )


def _replay(path: Path, policy: Path | None) -> CandidateReplay:
    snapshot = _read(path, RevisionCandidates, "snapshot", _SNAPSHOT_BYTES)
    changes = (
        CandidatePolicyChanges()
        if policy is None
        else _read(policy, CandidatePolicyChanges, "policy", _POLICY_BYTES)
    )
    return replay_candidate_pool(snapshot.pool, changes.apply_to(snapshot.pool.policy))


def _example(document: str) -> BoundaryModel:
    if document == "snapshot":
        return _demo_snapshot()
    request = _demo_request()
    if document == "request":
        return request
    selection = select_hard_examples(request)
    reviews = _demo_reviews(selection)
    if document == "reviews":
        return reviews
    return _Demo(selection=selection, evaluation=evaluate_hard_examples(selection, reviews))


def _run(args: argparse.Namespace) -> BoundaryModel:
    if args.hard_action == "replay":
        return _replay(args.snapshot, args.policy)
    if args.hard_action in {"demo", "example"}:
        return _example("demo" if args.hard_action == "demo" else args.document)
    request = _read(args.request, HardExampleRequest, "request", _REQUEST_BYTES)
    selection = select_hard_examples(request)
    if args.hard_action == "select":
        return selection
    frozen = read_selection(args.selection)
    if frozen != selection:
        message = "Selection does not match the request replay. Check both frozen inputs."
        raise ValueError(message)
    if args.hard_action == "template":
        return review_template(selection)
    document = _read(args.reviews, ReviewDocument, "reviews", _REVIEWS_BYTES)
    return evaluate_hard_examples(selection, document.resolve(selection))


def _selection_text(report: HardExampleReport) -> str:
    lines = [
        f"Selection {report.selection_digest}",
        (
            f"Eligible regions {report.eligible_regions}, groups {report.eligible_groups}, "
            f"excluded {len(report.exclusions)}"
        ),
        f"Budget per strategy {report.budget}, shortfall {report.shortfall}",
    ]
    for group in report.strategies:
        names = ", ".join(repr(item.region_id) for item in group.picks)
        lines.append(f"  {group.strategy:<12} {names or '(no picks)'}")
    return "\n".join(lines)


def _evaluation_text(report: HardExampleEvaluation) -> str:
    lines = [
        f"Reviews {report.reviews_digest}",
        "Strategy      Reviewed   Confirmed   Independent   Time (ms)   Cost (CNY nanos)",
    ]
    lines.extend(
        f"{group.strategy:<12} {group.reviewed:>9} {group.confirmed_errors:>11} "
        f"{group.independent_errors:>13} {group.review_ms:>11} {group.cost_nanos:>18}"
        for group in report.strategies
    )
    return "\n".join(lines)


def _render(report: BoundaryModel, *, as_json: bool) -> str:
    if as_json:
        return report.model_dump_json()
    if isinstance(report, HardExampleReport):
        return _selection_text(report)
    if isinstance(report, HardExampleEvaluation):
        return _evaluation_text(report)
    if isinstance(report, _Demo):
        return "\n".join(
            (
                "Synthetic wheat crops, simulated reviews and costs. Encoder quality untested.",
                _selection_text(report.selection),
                _evaluation_text(report.evaluation),
            )
        )
    return report.model_dump_json(indent=2)


def dispatch(args: argparse.Namespace) -> None:
    """Complete validation before emitting output, without opening an application database."""
    try:
        report = _run(args)
    except (OSError, ValidationError):
        Console(stderr=True).file.write("Could not read or validate hard-example inputs.\n")
        raise SystemExit(2) from None
    except ValueError as error:
        Console(stderr=True).file.write(f"Invalid hard-example experiment. {error}\n")
        raise SystemExit(2) from None
    Console().file.write(_render(report, as_json=getattr(args, "json", False)) + "\n")
