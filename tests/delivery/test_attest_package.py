# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Defensive snapshot tests using generated directories and portable tar exports."""

import gzip
import io
import os
import tarfile
from pathlib import Path

import pytest

from datakeel.core.errors import ValidationError
from datakeel.delivery import attest_package, attest_package_tar
from datakeel.delivery.attest_package import PackageLimits, package_snapshot
from datakeel.delivery.reconcile import reconcile


def _pack(root: Path, output: Path, *, compressed: bool = False) -> None:
    with tarfile.open(output, "w:gz" if compressed else "w") as archive:
        for item in sorted(root.rglob("*")):
            archive.add(item, arcname=item.relative_to(root).as_posix(), recursive=False)


@pytest.mark.parametrize("form", ["directory", "tar", "gzip"])
def test_consistent_private_snapshot(package: Path, tmp_path: Path, form: str) -> None:
    """Later replacement of the input never changes the bytes hashed or reconciled."""
    source = package
    if form != "directory":
        source = tmp_path / "package.tar"
        _pack(package, source, compressed=form == "gzip")
    with package_snapshot(source) as root:
        original = (root / "MANIFEST.json").read_bytes()
        (package / "MANIFEST.json").write_bytes(b"replaced")
        if form != "directory":
            source.write_bytes(b"replaced")
        assert (root / "MANIFEST.json").read_bytes() == original
        assert reconcile(root).passed
    assert not root.exists()


def test_long_export_pax_path(tmp_path: Path) -> None:
    """The official export format uses local PAX paths for long portable basenames."""
    long_name = "x" * 150
    member = tarfile.TarInfo(long_name)
    member.size = 1
    source = tmp_path / "long.tar.gz"
    with tarfile.open(source, "w:gz") as archive:
        archive.addfile(member, io.BytesIO(b"x"))
    with package_snapshot(source) as root:
        assert (root / long_name).read_bytes() == b"x"


def _reject_copy(*args: object) -> None:
    pytest.fail("Untrusted member set was opened for copying before preflight completed")


@pytest.mark.parametrize("form", ["directory", "gzip"])
@pytest.mark.parametrize("limit", ["members", "total_bytes", "document_bytes", "file_bytes"])
def test_preflight_quotas(
    package: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, limit: str
) -> None:
    """Member and byte limits apply before materializing any files."""
    source = package
    if form == "gzip":
        source = tmp_path / "delivery.tar.gz"
        _pack(package, source, compressed=True)
    monkeypatch.setattr(attest_package, "copy_member", _reject_copy)
    monkeypatch.setattr(attest_package_tar, "copy_member", _reject_copy)
    with (
        pytest.raises(ValidationError),
        package_snapshot(source, limits=PackageLimits.model_validate({limit: 1})),
    ):
        pytest.fail("oversized inventory accepted")


@pytest.mark.parametrize("kind", ["symlink", "symlink-directory", "hardlink", "fifo", "root-link"])
def test_directory_rejects_links_and_specials(
    package: Path, tmp_path: Path, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Untrusted filesystem objects are classified without opening or following them."""
    path = package / "unexpected"
    source = package
    if kind == "symlink":
        path.symlink_to(package / "MANIFEST.json")
    elif kind == "symlink-directory":
        path.symlink_to(tmp_path)
    elif kind == "hardlink":
        path.hardlink_to(package / "MANIFEST.json")
    elif kind == "root-link":
        source = tmp_path / "root-link"
        source.symlink_to(package)
    else:
        os.mkfifo(path)
    monkeypatch.setattr(attest_package, "copy_member", _reject_copy)
    with pytest.raises(ValidationError, match="regular files"), package_snapshot(source):
        pytest.fail("link or special file accepted")


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("../target", tarfile.REGTYPE),
        ("/outside", tarfile.REGTYPE),
        ("a/./b", tarfile.REGTYPE),
        ("a\\b", tarfile.REGTYPE),
        ("a:b", tarfile.REGTYPE),
        ("legit", tarfile.REGTYPE),
        ("LEGIT", tarfile.REGTYPE),
        ("legit/child", tarfile.REGTYPE),
        ("link", tarfile.SYMTYPE),
        ("link", tarfile.LNKTYPE),
        ("pipe", tarfile.FIFOTYPE),
        ("device", tarfile.CHRTYPE),
    ],
)
def test_invalid_late_archive_member_precedes_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, kind: bytes
) -> None:
    """One unsafe member invalidates the entire inventory before even the first copy."""
    source = tmp_path / "bad.tar"
    with tarfile.open(source, "w") as archive:
        archive.addfile(tarfile.TarInfo("legit"))
        member = tarfile.TarInfo(name)
        member.type = kind
        archive.addfile(member)
    monkeypatch.setattr(attest_package_tar, "copy_member", _reject_copy)
    with pytest.raises(ValidationError), package_snapshot(source):
        pytest.fail("unsafe tar member accepted")


@pytest.mark.parametrize("fault", ["pax", "pax-size", "truncated", "trailing", "gzip-crc"])
def test_reject_resource_or_boundary_confusion(tmp_path: Path, fault: str) -> None:
    """Reject unbounded extended records, size overrides, incomplete and appended archives."""
    source = tmp_path / "bad.tar"
    header = tarfile.TarInfo("payload")
    with tarfile.open(source, "w") as archive:
        if fault == "pax":
            header.pax_headers["path"] = "x" * 20_000
        if fault == "pax-size":
            header.pax_headers["size"] = "500"
        archive.addfile(header)
    data = source.read_bytes()
    if fault == "truncated":
        source.write_bytes(data[:1024])
    if fault == "trailing":
        source.write_bytes(data + tarfile.TarInfo("trailer").tobuf())
    if fault == "gzip-crc":
        compressed = bytearray(gzip.compress(data))
        compressed[-8] ^= 1
        source.write_bytes(compressed)
    with pytest.raises(ValidationError), package_snapshot(source):
        pytest.fail("invalid archive accepted")


def test_during_copy_replacement_detected(
    package: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Replacing a regular entry with an external symlink during the copy fails closed."""
    outside = tmp_path / "external"
    outside.write_bytes(b"outside")
    copy = attest_package.copy_member

    def replace(raw: io.BufferedReader, target: Path, size: int) -> None:
        original = package / target.name
        if target.name == "RECORDS.json":
            original.unlink()
            original.symlink_to(outside)
        copy(raw, target, size)

    monkeypatch.setattr(attest_package, "copy_member", replace)
    with pytest.raises(ValidationError, match="changed"), package_snapshot(package):
        pytest.fail("changed directory accepted")


@pytest.mark.parametrize("member", ["envelope.json", "ENVELOPE.json", "nested/part"])
def test_flat_sidecar_preflights_document_limits(
    tmp_path: Path, member: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject aliased or oversized sidecar documents and nested members before copying."""
    root = tmp_path / "side"
    root.mkdir()
    item = root / member
    item.parent.mkdir(exist_ok=True)
    item.write_bytes(b"123")
    limits = PackageLimits(document_names=frozenset({"envelope.json"}), document_bytes=2, flat=True)
    monkeypatch.setattr(attest_package, "copy_member", _reject_copy)
    with pytest.raises(ValidationError), package_snapshot(root, limits=limits):
        pytest.fail("invalid flat sidecar accepted")
