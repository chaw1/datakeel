# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the advertised file-only command through the real application entry point."""

import sys
from pathlib import Path
from typing import NoReturn

import pytest
import yaml

from datakeel import cli
from datakeel.core.metric_verify_models import MetricVerificationResult, SqlWitness

_CORPUS = Path(__file__).parents[1] / "metrics" / "witnesses"


def _offline(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    def unexpected() -> NoReturn:
        pytest.fail("Offline dispatch initialized application or catalog state")

    for name in ("Database", "get_settings", "load_config", "configure_logging"):
        monkeypatch.setattr(cli, name, unexpected)
    monkeypatch.setattr(sys, "argv", ["datakeel", "metric-verify", *arguments])
    cli.main()


@pytest.mark.parametrize("extension", ["json", "yaml"])
def test_explicit_profile_never_opens_business_catalog(
    extension: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A configured business database is irrelevant to either accepted input format."""
    source = tmp_path / f"profile.{extension}"
    business = tmp_path / "catalog.sqlite"
    monkeypatch.setenv("DATAKEEL_DATABASE_URL", f"sqlite:///{business}")
    request = SqlWitness.model_validate_json((_CORPUS / "count_star.json").read_bytes()).request
    source.write_text(
        request.model_dump_json()
        if extension == "json"
        else yaml.safe_dump(request.model_dump(mode="json"))
    )
    _offline(monkeypatch, "--profile", str(source))
    result = MetricVerificationResult.model_validate_json(capsys.readouterr().out)
    assert result.status == "NO_COUNTEREXAMPLE_WITHIN_BUDGET"
    assert result.instances == 64
    assert not business.exists()


def test_cli_witness_out_and_single_fixture_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The captured artifact is sufficient on its own after the input file disappears."""
    source = tmp_path / "profile.json"
    artifact = tmp_path / "witness.json"
    request = SqlWitness.model_validate_json((_CORPUS / "stale_revision.json").read_bytes()).request
    source.write_text(request.model_dump_json())
    with pytest.raises(SystemExit) as code:
        _offline(monkeypatch, "--profile", str(source), "--witness-out", str(artifact))
    assert code.value.code == 1
    result = MetricVerificationResult.model_validate_json(capsys.readouterr().out)
    assert result.witness == SqlWitness.model_validate_json(artifact.read_bytes())
    source.unlink()
    with pytest.raises(SystemExit) as replay:
        _offline(monkeypatch, "--replay", str(artifact))
    assert replay.value.code == 1
    assert MetricVerificationResult.model_validate_json(capsys.readouterr().out).instances == 1


def test_cli_reports_unsupported_business_meaning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Unsupported obligations consume zero fixtures and yield a distinct exit status."""
    request = SqlWitness.model_validate_json((_CORPUS / "count_star.json").read_bytes()).request
    source = tmp_path / "unsupported.json"
    source.write_text(
        request.model_copy(update={"required_semantics": ("FX restatement",)}).model_dump_json()
    )
    with pytest.raises(SystemExit) as code:
        _offline(monkeypatch, "--profile", str(source))
    assert code.value.code == 2
    result = MetricVerificationResult.model_validate_json(capsys.readouterr().out)
    assert result.status == "UNRESOLVED"
    assert result.instances == 0


def test_cli_rejects_catalog_url_in_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unknown source URL fields fail before a fixture or application database opens."""
    source = tmp_path / "profile.yaml"
    request = SqlWitness.model_validate_json((_CORPUS / "count_star.json").read_bytes()).request
    source.write_text(yaml.safe_dump({**request.model_dump(mode="json"), "source_url": "unused"}))
    with pytest.raises(SystemExit) as code:
        _offline(monkeypatch, "--profile", str(source))
    assert code.value.code == 2
