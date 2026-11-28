# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run four research engines on explicitly supplied local JSON files."""

import argparse
from collections.abc import Callable, Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import AwareDatetime, TypeAdapter
from rich.console import Console

from datakeel.annotation_qa.prediction import rank_predictions
from datakeel.cli.parsers import CommandGroup
from datakeel.core.annotation_prediction_models import (
    PredictionArtifact,
    PredictionRankingReport,
    PredictionSnapshot,
    RankingPolicy,
)
from datakeel.core.document_interchange_models import HybridChunk, NormalizedDocumentProjection
from datakeel.core.models import BoundaryModel
from datakeel.core.review_batch_models import (
    AssetId,
    RetainedCaptionReport,
    RetainedCaptionRequest,
    ReviewBatchProjection,
    SimilarityEdge,
)
from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    ConformalTable,
    EvaluationReport,
    IsotonicTable,
)
from datakeel.datasheets.document_chunking import chunk_document
from datakeel.datasheets.document_interchange import MAX_INPUT_BYTES, parse_document_interchange
from datakeel.harness.routing_calibration import fit_isotonic
from datakeel.harness.routing_calibration_eval import evaluate_conformal
from datakeel.harness.routing_conformal import fit_conformal
from datakeel.training.review_batches import build_review_batches, evaluate_retained_captions


class _LabelInput(BoundaryModel):
    artifact: PredictionArtifact
    snapshot: PredictionSnapshot
    policy: RankingPolicy = RankingPolicy()


class _EdgeInput(BoundaryModel):
    edges: tuple[SimilarityEdge, ...]
    asset_ids: tuple[AssetId, ...] = ()


_EDGE_FILE = TypeAdapter(_EdgeInput | tuple[SimilarityEdge, ...])


class _ReviewReport(BoundaryModel):
    projection: ReviewBatchProjection
    captions: RetainedCaptionReport | None


class _ChunkReport(BoundaryModel):
    projection: NormalizedDocumentProjection
    chunks: tuple[HybridChunk, ...]


class _RoutingInput(BoundaryModel):
    calibration: tuple[CalibrationObservation, ...]
    evaluation: tuple[CalibrationObservation, ...]
    as_of: AwareDatetime
    expires_at: AwareDatetime


class _RoutingReport(BoundaryModel):
    isotonic: IsotonicTable
    conformal: ConformalTable
    evaluation: EvaluationReport


def _positive_integer(value: str) -> int:
    number = int(value)
    if number < 1:
        msg = "expected a positive integer"
        raise argparse.ArgumentTypeError(msg)
    return number


def _alpha(value: str) -> Decimal:
    try:
        budget = Decimal(value)
    except InvalidOperation as error:
        msg = "expected a decimal error budget"
        raise argparse.ArgumentTypeError(msg) from error
    if not budget.is_finite() or not 0 < budget < 1:
        msg = "alpha must be strictly between zero and one"
        raise argparse.ArgumentTypeError(msg)
    return budget


def _file_parser(
    commands: CommandGroup, name: str, filename: str, description: str
) -> argparse.ArgumentParser:
    parser = commands.add_parser(name)
    parser.description = description
    parser.add_argument("path", type=Path, metavar=filename)
    parser.add_argument(
        "--json", action="store_true", dest="json_output", help="Emit a JSON report"
    )
    return parser


def register_parser(commands: CommandGroup) -> None:
    """Register local file selectors and offline analysis options."""
    labels = _file_parser(commands, "audit-labels", "predictions.json", "Rank labels for review.")
    labels.add_argument("--top-k", type=_positive_integer, help="Show the first N ranked labels")
    batches = _file_parser(
        commands,
        "audit-review-batches",
        "edges.json",
        "Project similarity edges into review batches.",
    )
    batches.add_argument("--max-cluster", type=_positive_integer, default=8)
    batches.add_argument("--captions", type=Path, help="Audit a retained-caption proposal")
    chunks = _file_parser(commands, "chunk-document", "layout.json", "Chunk a layout-v1 document.")
    chunks.add_argument("--max-chars", type=_positive_integer, default=800)
    chunks.add_argument("--max-tokens", type=_positive_integer, default=256)
    routing = _file_parser(
        commands,
        "calibrate-routing",
        "observations.json",
        "Fit and evaluate offline routing tables.",
    )
    routing.add_argument("--alpha", type=_alpha, default=Decimal("0.1"), help="Total error budget")


def _label_summary(report: PredictionRankingReport, total: int) -> Iterator[str]:
    yield f"Ranked {len(report.ranked)} of {total} labels ({len(report.excluded)} excluded)."
    for item in report.ranked:
        yield f"  {item.row.sample_id!r}: suspicion={item.suspicion:.6g}"
    for group in report.groups:
        yield (
            f"Group {group.group!r}: {group.mode}, thresholds="
            f"({group.negative_threshold}, {group.positive_threshold}), reasons={group.reasons}"
        )


def _labels(args: argparse.Namespace) -> tuple[BoundaryModel, Iterator[str]]:
    request = _LabelInput.model_validate_json(args.path.read_bytes())
    report = rank_predictions(request.artifact, request.snapshot, request.policy)
    total = len(report.ranked)
    if args.top_k is not None:
        report = report.model_copy(update={"ranked": report.ranked[: args.top_k]})
    return report, _label_summary(report, total)


def _review_summary(report: _ReviewReport) -> Iterator[str]:
    projection = report.projection
    yield (
        f"Batches: {len(projection.batches)} (cap {projection.max_cluster_size}), "
        f"review pairs: {projection.review_pair_count}, "
        f"skipped bridges: {len(projection.skipped_bridges)}."
    )
    if report.captions is not None:
        yield (
            f"Captions audited: {len(report.captions.findings)}, "
            f"recommended to keep: {len(report.captions.recommend_keep_ids)}."
        )


def _batches(args: argparse.Namespace) -> tuple[BoundaryModel, Iterator[str]]:
    source = _EDGE_FILE.validate_json(args.path.read_bytes())
    request = source if isinstance(source, _EdgeInput) else _EdgeInput(edges=source)
    projection = build_review_batches(request.edges, args.max_cluster, asset_ids=request.asset_ids)
    captions = None
    if args.captions is not None:
        proposal = RetainedCaptionRequest.model_validate_json(args.captions.read_bytes())
        captions = evaluate_retained_captions(proposal)
    report = _ReviewReport(projection=projection, captions=captions)
    return report, _review_summary(report)


def _chunks(args: argparse.Namespace) -> tuple[BoundaryModel, Iterator[str]]:
    path: Path = args.path
    with path.open("rb") as handle:
        projection = parse_document_interchange(handle.read(MAX_INPUT_BYTES + 1))
    chunks = chunk_document(projection, max_chars=args.max_chars, max_tokens=args.max_tokens)
    report = _ChunkReport(projection=projection, chunks=chunks)
    return report, iter(
        (
            f"Chunks: {len(chunks)} from {len(projection.blocks)} blocks.",
            f"Raw SHA-256: {projection.raw_bytes_sha256}",
            f"NFC text SHA-256: {projection.nfc_text_sha256}",
        )
    )


def _routing_summary(report: _RoutingReport) -> Iterator[str]:
    yield f"Isotonic segments: {len(report.isotonic.rates)} ({report.isotonic.mode})."
    for tier, threshold in enumerate(report.conformal.thresholds, start=1):
        cutoff = "infinity" if threshold.cutoff is None else str(threshold.cutoff)
        yield f"Tier {tier}: n={threshold.n}, rank={threshold.rank}, cutoff={cutoff}."
    evaluation = report.evaluation
    yield (
        f"Abstention: {evaluation.abstention_rate:.2%} of {evaluation.samples} held-out requests, "
        f"expected cost: {evaluation.expected_cost}."
    )


def _routing(args: argparse.Namespace) -> tuple[BoundaryModel, Iterator[str]]:
    request = _RoutingInput.model_validate_json(args.path.read_bytes())
    isotonic = fit_isotonic(request.calibration, expires_at=request.expires_at)
    conformal = fit_conformal(request.calibration, alpha=args.alpha, expires_at=request.expires_at)
    evaluation = evaluate_conformal(
        conformal, request.evaluation, as_of=request.as_of, error_table=isotonic
    )
    report = _RoutingReport(isotonic=isotonic, conformal=conformal, evaluation=evaluation)
    return report, _routing_summary(report)


_HANDLERS: dict[str, Callable[[argparse.Namespace], tuple[BoundaryModel, Iterator[str]]]] = {
    "audit-labels": _labels,
    "audit-review-batches": _batches,
    "chunk-document": _chunks,
    "calibrate-routing": _routing,
}


def dispatch(args: argparse.Namespace) -> None:
    """Write the requested report to stdout or a file/input diagnostic to stderr."""
    try:
        report, summary = _HANDLERS[args.command](args)
    except (ValueError, OSError) as error:
        Console(stderr=True).file.write(f"Invalid {args.command} input: {error}\n")
        raise SystemExit(2) from error
    output = Console().file
    if args.json_output:
        output.write(report.model_dump_json() + "\n")
    else:
        for line in summary:
            output.write(line + "\n")


OFFLINE_COMMANDS = dict.fromkeys(_HANDLERS, dispatch)
