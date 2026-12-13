# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Extract boat samples from an aerial photograph and simulate three reviewers."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from datakeel.core.annotation_models import (
    AnnotationBatch,
    AnnotationBox,
    AnnotationRecord,
    AnnotationSpan,
    NearDuplicatePair,
)
from datakeel.core.errors import ValidationError
from datakeel.core.models import BoundaryModel

ANNOTATORS = ("reviewer-amber", "reviewer-cobalt", "reviewer-jade")
_PHOTO = Path(__file__).with_name("assets") / "harbor" / "marina.jpg"
_PHOTO_SHA256 = "4314a508ba1d76c7febe274e68eb5a9d5a98b0dfbe9a9969ad200c381ea0589a"
_WIDTH, _HEIGHT = 320, 240
# Half-open xyxy boxes on the bundled 1920 x 1253 photo. Each review is about
# the boat in the middle of the tile, including the direction its bow points.
_BOATS = (
    ("bow_up", 433, 126, 473, 201),
    ("bow_down", 504, 150, 543, 222),
    ("bow_up", 253, 949, 311, 1042),
    ("bow_down", 806, 150, 850, 229),
    ("bow_up", 976, 311, 1022, 382),
    ("bow_down", 847, 487, 893, 565),
    ("bow_up", 562, 377, 615, 476),
    ("bow_up", 165, 363, 206, 443),
    ("bow_down", 228, 389, 277, 469),
    ("bow_up", 805, 465, 857, 555),
    ("bow_down", 642, 416, 684, 496),
    ("bow_up", 436, 668, 483, 751),
    ("bow_down", 257, 720, 308, 812),
    ("bow_up", 620, 727, 666, 819),
    ("bow_down", 550, 817, 603, 916),
    ("bow_up", 800, 903, 855, 1006),
    ("bow_down", 1445, 878, 1497, 985),
    ("bow_up", 1669, 841, 1726, 925),
    ("bow_down", 1334, 848, 1390, 942),
    ("bow_up", 1218, 736, 1299, 863),
    ("bow_down", 1132, 1013, 1207, 1155),
    ("bow_up", 1485, 774, 1534, 866),
    ("bow_down", 588, 718, 634, 803),
)
SAMPLE_COUNT = len(_BOATS) + 1
_DUPLICATE_INDEX = 7
_CONFLICT_INDEX = 3
_SPAN_ERROR_INDEX = 2
_REGRESSION_INDEX = 12
_BOUNDARY_INDEX = 9
_MISSED_BOX_INDEX = 10


class AnnotationQASamples(BoundaryModel):
    """Keep generated source files beside reproducible initial and repaired panels."""

    paths: tuple[Path, ...]
    initial: AnnotationBatch
    reworked: AnnotationBatch


def _record(image: Image.Image, index: int, path: Path) -> AnnotationRecord:
    scene = index if index < _DUPLICATE_INDEX else index - 1
    direction, x1, y1, x2, y2 = _BOATS[scene]
    left, top = (x1 + x2 - _WIDTH) // 2, (y1 + y2 - _HEIGHT) // 2
    image.crop((left, top, left + _WIDTH, top + _HEIGHT)).save(path)
    text = f"Marina Aster, berth {scene:02d}."
    return AnnotationRecord(
        sample_id=path.name,
        annotator_id=ANNOTATORS[0],
        labels=(direction,),
        boxes=_boat(x1 - left, y1 - top, x2 - left, y2 - top),
        spans=_name(7, 12),
        attributes={"note": text, "crop_x": left, "crop_y": top},
        text_length=len(text),
        image_width=_WIDTH,
        image_height=_HEIGHT,
    )


def _boat(x1: float, y1: float, x2: float, y2: float) -> tuple[AnnotationBox, ...]:
    return (AnnotationBox(category="boat", x1=x1, y1=y1, x2=x2, y2=y2),)


def _name(start: int, end: int) -> tuple[AnnotationSpan, ...]:
    return (AnnotationSpan(category="marina_name", start=start, end=end),)


_PLANTED: dict[int, dict[str, object]] = {
    0: {"labels": ("bow_down",)},
    1: {"boxes": _boat(180, 80, 140, 160)},
    _SPAN_ERROR_INDEX: {"spans": _name(7, 200)},
    _CONFLICT_INDEX: {"labels": ("bow_up", "bow_down")},
    4: {"boxes": _boat(0, 0, _WIDTH, _HEIGHT)},
    5: {"boxes": _boat(20, 116, 300, 124)},
    _BOUNDARY_INDEX: {"spans": _name(7, 14)},
    _MISSED_BOX_INDEX: {"boxes": ()},
}


def _plant(record: AnnotationRecord, index: int) -> AnnotationRecord:
    """Everyone mislabels the duplicate. Only the third reviewer adds the other errors."""
    if index == _DUPLICATE_INDEX:
        return record.model_copy(update={"labels": ("bow_down",)})
    if record.annotator_id != ANNOTATORS[2] or index not in _PLANTED:
        return record
    return record.model_copy(update=_PLANTED[index])


def _batch(records: tuple[AnnotationRecord, ...]) -> AnnotationBatch:
    return AnnotationBatch(
        annotations=records,
        near_duplicates=(
            NearDuplicatePair(sample_id="harbor-06.png", other_sample_id="harbor-07.png"),
        ),
        exclusive_label_groups=(("bow_up", "bow_down"),),
    )


def generate_annotation_qa_samples(directory: Path) -> AnnotationQASamples:
    """Write 24 aerial tiles, generated notes and panels with ten kinds of suspicion.

    Span coordinates refer to the note in each record's attributes. The
    reworked panel fixes the planted issues and introduces one new invalid span,
    making both improvement and regression visible without a model or network.
    """
    photo = _PHOTO.read_bytes()
    if sha256(photo).hexdigest() != _PHOTO_SHA256:
        message = "Harbor photo checksum mismatch. Boat coordinates require the bundled photo."
        raise ValidationError(message)
    directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    initial: list[AnnotationRecord] = []
    reworked: list[AnnotationRecord] = []
    with Image.open(BytesIO(photo)) as image:
        for index in range(SAMPLE_COUNT):
            path = directory / f"harbor-{index:02d}.png"
            reference = _record(image, index, path)
            paths.append(path)
            for annotator in ANNOTATORS:
                record = reference.model_copy(update={"annotator_id": annotator})
                initial.append(_plant(record, index))
                if index == _REGRESSION_INDEX and annotator == ANNOTATORS[2]:
                    record = record.model_copy(update={"spans": _name(-1, 12)})
                reworked.append(record)
    samples = AnnotationQASamples(
        paths=tuple(paths), initial=_batch(tuple(initial)), reworked=_batch(tuple(reworked))
    )
    for name, panel in (("initial", samples.initial), ("reworked", samples.reworked)):
        (directory / f"{name}.json").write_text(panel.model_dump_json(indent=2) + "\n")
    return samples
