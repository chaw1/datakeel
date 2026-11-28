# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Exercise the offline command, digest trust boundary and failure atomicity."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from datakeel import cli
from datakeel.core.corpus_shift_report import ShiftReport
from tests.llm_data.test_shift_inputs import file_sha256, instruction, manifest, shard

if TYPE_CHECKING:
    from collections.abc import Callable


def _forbidden(*_args: object, **_kwargs: object) -> None:
    pytest.fail("The offline command initialized a business service")


@pytest.fixture
def invoke(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> Callable[..., tuple[int, str, str]]:
    """Use normal argument parsing and reject any attempt to initialize application services."""
    for name in ("Database", "get_settings", "load_config", "configure_logging"):
        monkeypatch.setattr(cli, name, _forbidden)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))

    def run(reference: Path, candidate: Path, *options: str) -> tuple[int, str, str]:
        argv = [
            "datakeel",
            "corpus-shift",
            "--reference",
            str(reference),
            "--candidate",
            str(candidate),
            "--json",
            *options,
        ]
        monkeypatch.setattr(sys, "argv", argv)
        code = 0
        try:
            cli.main()
        except SystemExit as error:
            code = int(error.code or 0)
        output = capsys.readouterr()
        assert list(scratch.iterdir()) == []
        return code, output.out, output.err

    return run


def test_cli_complete_private_output(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]]
) -> None:
    """Bind the parent and source digests and keep original private fields off both channels."""
    row = instruction(3, "rare")
    row.update(instruction="敏感占位短词", output="秘密", id="private-personal-id")
    file = shard(tmp_path / "private-filename.jsonl", [row], origin="synthetic")
    ref = manifest(tmp_path / "reference.json", [file], generation="g1")
    new_file = shard(tmp_path / "candidate.jsonl", [instruction(4)])
    new = manifest(
        tmp_path / "candidate.json",
        [new_file],
        generation="g2",
        parent_sha256=file_sha256(ref),
    )
    code, stdout, stderr = invoke(ref, new)
    assert code == 0, stderr
    report = json.loads(stdout)
    assert ShiftReport.model_validate_json(stdout).complete
    assert report["global_comparison"]["by_document"]["jsd"] == 1
    assert file_sha256(ref) in stdout
    assert file["sha256"] in stdout
    serialized = json.dumps(report, ensure_ascii=False) + stderr
    for key in ("id", "instruction", "output"):
        text = str(row[key])
        assert text not in serialized
        assert hashlib.sha256(text.encode()).hexdigest() not in serialized
    assert str(tmp_path) not in serialized
    assert "private-filename" not in serialized


@pytest.mark.parametrize(
    "error", ["digest", "unlisted-file", "alias", "false-signature", "unknown-format"]
)
def test_invalid_file_manifest_has_no_report(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]], error: str
) -> None:
    """Reject missing, aliased or unpinned files, unsupported formats and invented trust."""
    entry = shard(tmp_path / "source.jsonl", [instruction(0)])
    ref = manifest(tmp_path / "ref.json", [entry])
    bad = dict(entry)
    match error:
        case "digest":
            bad["sha256"] = "a" * 64
        case "unlisted-file":
            bad["path"] = "missing.jsonl"
        case "alias":
            (tmp_path / "alias.jsonl").hardlink_to(tmp_path / "source.jsonl")
            bad["path"] = "alias.jsonl"
        case "false-signature":
            bad["evidence"] = "verified"
        case "unknown-format":
            bad["format"] = "unknown"
    files = [entry, bad] if error == "alias" else [bad]
    candidate = manifest(tmp_path / "new.json", files)
    code, stdout, stderr = invoke(ref, candidate)
    assert code == 2
    assert stdout == ""
    assert stderr.strip()


@pytest.mark.parametrize(
    "failure",
    ["duplicate-id", "oversized", "malformed", "bad-review-ref", "missing-id", "quota"],
)
def test_late_scan_failure_has_no_report(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]], failure: str
) -> None:
    """Discard scratch state and stdout when input validation or a scratch write fails."""
    file = shard(tmp_path / "ref.jsonl", [instruction(1)])
    ref = manifest(tmp_path / "ref.json", [file])
    first = instruction(99)
    bad = instruction(100)
    match failure:
        case "duplicate-id":
            bad["id"] = first["id"]
        case "oversized":
            bad["output"] = "x" * (1 << 20)
        case "bad-review-ref":
            bad["review_ref"] = "private-review-id"
        case "missing-id":
            del bad["id"]
    rows = [instruction(i) for i in range(400)] if failure == "quota" else [first, bad]
    candidate_file = shard(tmp_path / "new.jsonl", rows)
    if failure == "malformed":
        with (tmp_path / "new.jsonl").open("ab") as stream:
            stream.write(b'{"id": "hidden-malformed-private-fragment"\n')
        candidate_file["sha256"] = file_sha256(tmp_path / "new.jsonl")
    candidate = manifest(tmp_path / "new.json", [candidate_file])
    options = ("--max-scratch-bytes", "32768") if failure == "quota" else ()
    code, stdout, stderr = invoke(ref, candidate, *options)
    assert (code, stdout) == (2, "")
    assert stderr.strip()
    assert "hidden-malformed-private-fragment" not in stderr
    assert "private-review-id" not in stderr


def test_line_limit_includes_terminator(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]]
) -> None:
    """Accept exactly 1 MiB and reject one extra physical byte despite identical data."""
    entry = shard(tmp_path / "boundary.jsonl", [instruction(3)])
    path = tmp_path / "boundary.jsonl"
    raw = path.read_bytes().rstrip(b"\n")
    limit = 1024 * 1024
    path.write_bytes(raw.ljust(limit - 1) + b"\n")
    entry["sha256"] = file_sha256(path)
    ref = manifest(tmp_path / "first.json", [entry])
    assert invoke(ref, ref)[0] == 0
    path.write_bytes(raw.ljust(limit) + b"\n")
    entry["sha256"] = file_sha256(path)
    ref = manifest(ref, [entry])
    code, stdout, _ = invoke(ref, ref)
    assert (code, stdout) == (2, "")


@pytest.mark.parametrize(
    "failure", ["escape", "different-buckets", "duplicate-keys", "oversized-manifest"]
)
def test_reject_ambiguous_or_unbounded_manifests(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]], failure: str
) -> None:
    """Keep comparison buckets fixed and local reads within declared snapshot boundaries."""
    entry = shard(tmp_path / "cur" / "input.jsonl", [instruction(1)])
    ref = manifest(tmp_path / "cur" / "ref.json", [entry])
    candidate = manifest(tmp_path / "cur" / "new.json", [entry])
    if failure == "escape":
        real_file = tmp_path / "outside.jsonl"
        real_file.write_text("outside", encoding="utf-8")
        symlink = tmp_path / "cur" / "link.jsonl"
        symlink.symlink_to(real_file)
        manifest(candidate, [{**entry, "path": symlink.name, "sha256": file_sha256(real_file)}])
    elif failure == "different-buckets":
        manifest(candidate, [entry], categories=["extra"])
    elif failure == "duplicate-keys":
        raw = ref.read_text(encoding="utf-8").replace('"v1"', '"v1","version":"v1"')
        candidate.write_text(raw, encoding="utf-8")
    else:
        candidate.write_bytes(ref.read_bytes() + b" " * (1 << 20))
    code, stdout, _ = invoke(ref, candidate)
    assert (code, stdout) == (2, "")


@pytest.mark.parametrize("error", ["duplicate-key", "ambiguous-format", "prompt-mismatch"])
def test_refuse_ambiguous_training_domains(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]], error: str
) -> None:
    """Each counted unit must have one document identity and one consistent training objective."""
    path = tmp_path / "ambiguous.jsonl"
    row = instruction(0)
    record_format = "instruction"
    if error == "prompt-mismatch":
        row = {
            "id": "pair",
            "chosen": [{"role": "user", "content": "left"}, {"role": "assistant", "content": "a"}],
            "rejected": [
                {"role": "user", "content": "right"},
                {"role": "assistant", "content": "b"},
            ],
        }
        record_format = "preference"
    elif error == "ambiguous-format":
        row.update(prompt="pair", chosen="yes", rejected="no")
    file = shard(path, [row], record_format=record_format)
    if error == "duplicate-key":
        raw = path.read_bytes().replace(b'{"id":', b'{"id":"first-id","id":')
        path.write_bytes(raw)
        file["sha256"] = file_sha256(path)
    ref = manifest(tmp_path / "ambiguous.json", [file])
    code, stdout, _ = invoke(ref, ref)
    assert (code, stdout) == (2, "")


def test_joint_stratum_limit_cannot_split_across_snapshots(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]]
) -> None:
    """Enforce the total report bound even when each input is independently within budget."""
    paths = []
    for start in (0, 33):
        files = [
            shard(tmp_path / f"empty-{i}.jsonl", [], source=f"source-{i}")
            for i in range(start, start + 33)
        ]
        paths.append(manifest(tmp_path / f"{start}.json", files))
    code, stdout, stderr = invoke(*paths)
    assert (code, stdout) == (2, "")
    assert "64" in stderr


def test_distinct_documents_cannot_claim_one_public_witness(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]]
) -> None:
    """Fail a nonunique public locator before it can falsely identify a review row."""
    first = instruction(1)
    second = {**instruction(2), "review_ref": first["review_ref"]}
    path = manifest(tmp_path / "manifest.json", [shard(tmp_path / "bad.jsonl", [first, second])])
    code, stdout, stderr = invoke(path, path)
    assert (code, stdout) == (2, "")
    assert str(first["review_ref"]) not in stderr


def test_console_entrypoint_keeps_business_database_absent(tmp_path: Path) -> None:
    """Run the installed executable from a different directory with isolated application paths."""
    file = shard(tmp_path / "inputs" / "fixture.jsonl", [instruction(0)])
    ref = manifest(tmp_path / "inputs" / "manifest.json", [file])
    home = tmp_path / "business-home"
    database = tmp_path / "business.sqlite"
    env = {
        **os.environ,
        "DATAKEEL_HOME": str(home),
        "DATAKEEL_DATABASE_URL": f"sqlite:///{database}",
    }
    command = [
        str(Path(sys.executable).with_name("datakeel")),
        "corpus-shift",
        "--reference",
        str(ref),
        "--candidate",
        str(ref),
        "--json",
    ]
    response = subprocess.run(  # noqa: S603
        command, cwd=tmp_path, env=env, capture_output=True, text=True, check=True
    )
    assert ShiftReport.model_validate_json(response.stdout).global_comparison.by_document.jsd == 0
    assert not database.exists()
    assert not home.exists()


def test_cli_limits_control_both_support_flags_and_public_handles(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]]
) -> None:
    """Suppress even authorized handles on request and use the configured support minimum."""
    left = manifest(tmp_path / "ref.json", [shard(tmp_path / "a.jsonl", [instruction(1, "rare")])])
    right = manifest(tmp_path / "new.json", [shard(tmp_path / "b.jsonl", [instruction(2)])])
    code, stdout, _ = invoke(left, right, "--min-documents", "1", "--witness-limit", "0")
    assert code == 0
    report = ShiftReport.model_validate_json(stdout)
    assert report.global_comparison.by_document.jsd == 1
    assert not report.global_comparison.flags
    assert not report.witnesses
    for option, value in (("--min-documents", "0"), ("--witness-limit", "33")):
        code, stdout, stderr = invoke(left, right, option, value)
        assert (code, stdout) == (2, "")
        assert stderr.strip()


def test_category_cap_includes_union_of_file_defaults(
    tmp_path: Path, invoke: Callable[..., tuple[int, str, str]]
) -> None:
    """Count reserved, row-level and file-only buckets across both manifests together."""
    categories = [f"c{i}" for i in range(253)]
    file = shard(tmp_path / "a.jsonl", [instruction(1)], category="only-in-reference")
    ref = manifest(tmp_path / "ref.json", [file], categories=categories)
    new = manifest(
        tmp_path / "new.json", [{**file, "category": "new-class"}], categories=categories
    )
    assert invoke(ref, ref)[0] == 0
    code, stdout, _ = invoke(ref, new)
    assert (code, stdout) == (2, "")
