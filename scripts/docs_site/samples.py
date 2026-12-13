# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Build the offline leakage example from two pinned Wikimedia Commons photographs."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

SAMPLE_ARCHIVE_REL = "docs/samples/warehouse-leakage-sample.zip"
SAMPLE_ROOT_NAME = "warehouse-leakage-sample"
_PHOTOS = Path(__file__).resolve().parents[2] / "docs/samples/warehouse"
_ZIP_EPOCH = (2026, 1, 1, 0, 0, 0)
_FILE_MODE = 0o644 << 16


@dataclass(frozen=True)
class _Photo:
    label: str
    author: str
    source: str
    sha256: str
    size: tuple[int, int]
    bbox: tuple[int, int, int, int]
    caption: str | None


# Unmodified 960 px Commons JPEG previews. Each box marks one example object.
_FORKLIFT = _Photo(
    label="forklift",
    author="AlfvanBeem",
    source="https://commons.wikimedia.org/wiki/File:BOSS_SISU_forklift_at_Dover_pic4.JPG",
    sha256="b758a5c42d54eb2892847accea7fc1352de1f0f8772f7177f07b7090052d348f",
    size=(960, 722),
    bbox=(178, 39, 672, 661),
    caption="A blue forklift with a raised spreader beside stacked containers at Dover.",
)
_PALLET = _Photo(
    label="pallet",
    author="ProjectManhattan",
    source="https://commons.wikimedia.org/wiki/File:Warehouse_goods.jpg",
    sha256="358623847ad6664416cbde7566a5b4a2f8a3bca6e23d86412bae95bf2678a3f6",
    size=(960, 540),
    bbox=(571, 242, 114, 120),
    caption=None,
)


def sample_archive_entries() -> tuple[tuple[str, bytes], ...]:
    """Pair each photo with its annotation and keep one exact copy in the test split."""
    entries: list[tuple[str, bytes]] = []
    for folder, photo in (
        ("train/loading-bay", _FORKLIFT),
        ("test/loading-bay-copy", _FORKLIFT),
        ("test/entrance", _PALLET),
    ):
        payload = (_PHOTOS / f"{photo.label}.jpg").read_bytes()
        if hashlib.sha256(payload).hexdigest() != photo.sha256:
            msg = f"Unexpected photo contents for {photo.label}. Verify the source and box."
            raise ValueError(msg)
        prefix = f"{SAMPLE_ROOT_NAME}/{folder}"
        entries.append((f"{prefix}/image.jpg", payload))
        annotation = {
            "width": photo.size[0],
            "height": photo.size[1],
            "annotations": [{"category": photo.label, "bbox": list(photo.bbox)}],
            "photo": {
                "author": photo.author,
                "source": photo.source,
                "license": "https://creativecommons.org/publicdomain/zero/1.0/",
                "sha256": photo.sha256,
            },
        }
        entries.append(
            (
                f"{prefix}/annotations.json",
                (json.dumps(annotation, indent=2) + "\n").encode("utf-8"),
            )
        )
        if photo.caption:
            entries.append((f"{prefix}/caption.txt", f"{photo.caption}\n".encode()))
    return tuple(sorted(entries))


def build_warehouse_sample_zip_bytes() -> bytes:
    """Build the same ZIP on every platform without recompressing the JPEGs."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w") as archive:
        for rel_path, payload in sample_archive_entries():
            info = zipfile.ZipInfo(filename=rel_path, date_time=_ZIP_EPOCH)
            info.create_system = 3
            info.external_attr = _FILE_MODE
            archive.writestr(info, payload)
    return buffer.getvalue()


def write_warehouse_sample_zip(destination: Path) -> Path:
    """Write the deterministic 3-image sample archive to destination."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(build_warehouse_sample_zip_bytes())
    return destination


def main() -> None:
    """Regenerate docs/samples/warehouse-leakage-sample.zip in the repository."""
    repo_root = Path(__file__).resolve().parents[2]
    write_warehouse_sample_zip(repo_root / SAMPLE_ARCHIVE_REL)


if __name__ == "__main__":
    main()
