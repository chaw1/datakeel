# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline registered-metric verification and single-witness replay."""

import argparse
from pathlib import Path

import yaml
from rich.console import Console

from datakeel.cli.parsers import CommandGroup
from datakeel.core.metric_verify_models import (
    MetricVerificationRequest,
    MetricVerificationResult,
    SqlWitness,
)
from datakeel.harness.metric_verify import replay_witness, verify_metric


def register_parser(commands: CommandGroup) -> None:
    """Register the two file-only input modes."""
    command = commands.add_parser("metric-verify")
    inputs = command.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--profile", type=Path, help="Frozen verification request (JSON or YAML)")
    inputs.add_argument("--replay", type=Path, help="Minimized SqlWitness JSON")
    command.add_argument("--witness-out", type=Path, help="Save a counterexample for replay")


def _inputs(args: argparse.Namespace) -> MetricVerificationResult:
    source: Path = args.replay or args.profile
    if args.witness_out and source.resolve() == args.witness_out.resolve():
        msg = "Witness output must differ from the input file"
        raise ValueError(msg)
    if args.replay:
        return replay_witness(SqlWitness.model_validate_json(source.read_bytes()))
    if source.suffix.lower() == ".json":
        request = MetricVerificationRequest.model_validate_json(source.read_bytes())
    else:
        request = MetricVerificationRequest.model_validate(yaml.safe_load(source.read_text()))
    return verify_metric(request)


def dispatch(args: argparse.Namespace) -> None:
    """Emit one JSON result before any settings, catalog or database initialization."""
    try:
        result = _inputs(args)
        if result.witness is not None and args.witness_out:
            args.witness_out.write_text(result.witness.model_dump_json(indent=2) + "\n")
    except (ValueError, OSError, yaml.YAMLError) as exc:
        msg = f"Invalid metric-verify input or output: {exc}"
        Console(stderr=True).file.write(msg + "\n")
        raise SystemExit(2) from exc
    Console().file.write(result.model_dump_json(indent=2) + "\n")
    if result.status == "UNRESOLVED":
        raise SystemExit(2)
    if result.status == "COUNTEREXAMPLE":
        raise SystemExit(1)
