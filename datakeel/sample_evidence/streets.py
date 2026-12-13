# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Materialize bundled street photographs, frame-specific annotations and review cases."""

from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import Field, TypeAdapter

from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel
from datakeel.sample_evidence.models import Annotation, AnnotationSidecar

_ROOT = Path(__file__).resolve().parents[1] / "assets" / "streets"
_SPLITS = {330: "train", 960: "val", 500: "test"}
Box = tuple[int, int, int, int]


class Rendition(BoundaryModel):
    """Describe one unmodified JPEG preview delivered by Wikimedia Commons."""

    width: Literal[330, 500, 960]
    height: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class StreetScene(BoundaryModel):
    """Bind photo provenance and selected objects in the 960-pixel reference frame."""

    name: str = Field(pattern=r"^[a-z-]+$")
    author: str
    source: str
    license: Literal["CC0-1.0"]
    thumbnail: str
    files: tuple[Rendition, ...]
    caption: str
    cars: tuple[Box, ...]
    persons: tuple[Box, ...]
    validation: Literal["omit-person", "missing-sidecar", "annotated"]

    def photo(self, rendition: Rendition) -> bytes:
        """Reject a missing or substituted asset before importing a dataset."""
        path = _ROOT / f"{self.name}-{rendition.width}.jpg"
        data = path.read_bytes()
        if sha256(data).hexdigest() != rendition.sha256:
            msg = f"Street photo checksum mismatch: {path.name}"
            raise ValidationError(msg)
        return data

    def annotations(self, rendition: Rendition) -> AnnotationSidecar | None:
        """Project reviewed boxes onto each JPEG and introduce gaps only in validation."""
        case = self.validation if _SPLITS[rendition.width] == "val" else "annotated"
        if case == "missing-sidecar":
            return None
        reference = next(item for item in self.files if _SPLITS[item.width] == "val")
        x_scale, y_scale = rendition.width / reference.width, rendition.height / reference.height
        labels = [
            Annotation(
                category=label,
                bbox=(
                    round(x * x_scale),
                    round(y * y_scale),
                    round(w * x_scale),
                    round(h * y_scale),
                ),
            )
            for label, boxes in (("car", self.cars), ("person", self.persons))
            if label != "person" or case != "omit-person"
            for x, y, w, h in boxes
        ]
        return AnnotationSidecar(width=rendition.width, height=rendition.height, annotations=labels)


def street_scenes() -> tuple[StreetScene, ...]:
    """Read the shipped catalog, including the sources and hashes for every resolution."""
    return TypeAdapter(tuple[StreetScene, ...]).validate_json((_ROOT / "catalog.json").read_bytes())


def write_street_evidence(directory: Path) -> None:
    """Stage paired photos and one intentional unreadable-file control in a fresh directory."""
    for scene in street_scenes():
        for rendition in scene.files:
            folder = directory / _SPLITS[rendition.width] / scene.name
            folder.mkdir(parents=True)
            (folder / "image.jpg").write_bytes(scene.photo(rendition))
            (folder / "caption.txt").write_text(scene.caption, encoding="utf-8")
            if (sidecar := scene.annotations(rendition)) is not None:
                (folder / "annotations.json").write_text(
                    sidecar.model_dump_json(indent=2), encoding="utf-8"
                )
    broken = directory / "test" / "interrupted-upload"
    broken.mkdir(parents=True)
    (broken / "image.jpg").write_bytes(b"Interrupted demo upload")
    (broken / "caption.txt").write_text("Interrupted upload.", encoding="utf-8")


def write_field_notes(directory: Path) -> list[Path]:
    """Pair public street photos with short notes, including two empty-text examples."""
    files: list[Path] = []
    for scene in street_scenes():
        photo = directory / f"{scene.name}.jpg"
        note = directory / f"{scene.name}.txt"
        preview = next(item for item in scene.files if _SPLITS[item.width] == "val")
        photo.write_bytes(scene.photo(preview))
        text = "" if scene.name in {"barcelona", "shibuya"} else scene.caption
        note.write_text(text, encoding="utf-8")
        files.extend((photo, note))
    return files
