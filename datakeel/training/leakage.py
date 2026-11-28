# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Find exact direct duplicate and group matches through shared 64-bit comparison."""

from collections import defaultdict
from collections.abc import Iterator
from itertools import combinations

from datakeel.core.training_models import (
    LeakageKind,
    LeakagePair,
    LeakageReport,
    SplitName,
    SplitRequest,
    SplitSet,
    TrainingSample,
)
from datakeel.operators.evidence.near_duplicate_hashes import (
    HashPair,
    compare_cross_hashes,
    compare_hashes,
)

type SignalPair = tuple[int, int, LeakageKind, int, str]
UNIFORM_COLOR_THRESHOLD = 12


def _image_confirmation(left: TrainingSample, right: TrainingSample) -> bool:
    if not left.image_uniform and not right.image_uniform:
        return True
    if not left.image_uniform or not right.image_uniform:
        return False
    if left.image_color is None or right.image_color is None:
        return False
    return all(
        abs(a - b) <= UNIFORM_COLOR_THRESHOLD
        for a, b in zip(left.image_color, right.image_color, strict=True)
    )


def _equal_pairs(samples: tuple[TrainingSample, ...], field: str) -> Iterator[SignalPair]:
    buckets: dict[str, list[int]] = defaultdict(list)
    for index, sample in enumerate(samples):
        value = sample.file.sha256 if field == "exact" else sample.group
        if value:
            buckets[value].append(index)
    kind: LeakageKind = "exact" if field == "exact" else "group"
    for indices in buckets.values():
        for left, right in combinations(indices, 2):
            yield (
                left,
                right,
                kind,
                0,
                "SHA-256 content equality" if field == "exact" else "Group key equality",
            )


def _hash_pairs(
    values: list[tuple[int, int]], threshold: int, partitions: tuple[int, ...] | None
) -> tuple[HashPair, ...]:
    hashes = [value for _, value in values]
    return (
        compare_hashes(hashes, threshold, mode="exact")
        if partitions is None
        else compare_cross_hashes(hashes, [partitions[index] for index, _ in values], threshold)
    ).pairs


def _image_pairs(
    samples: tuple[TrainingSample, ...], threshold: int, partitions: tuple[int, ...] | None
) -> Iterator[SignalPair]:
    values = [
        (index, value)
        for index, sample in enumerate(samples)
        if (value := sample.image_hash) is not None
    ]
    for left, right, distance in _hash_pairs(values, threshold, partitions):
        if not _image_confirmation(samples[values[left][0]], samples[values[right][0]]):
            continue
        yield (
            values[left][0],
            values[right][0],
            "image",
            distance,
            f"64-bit dHash Hamming distance <= {threshold}"
            + (
                f"; low-texture RGB channel difference <= {UNIFORM_COLOR_THRESHOLD}"
                if samples[values[left][0]].image_uniform
                else ""
            ),
        )


def signal_pairs(
    samples: tuple[TrainingSample, ...], request: SplitRequest
) -> Iterator[SignalPair]:
    """Yield all direct measured edges, using lossless comparison rather than prefix blocking."""
    yield from _signal_pairs(samples, request, None)


def _signal_pairs(
    samples: tuple[TrainingSample, ...], request: SplitRequest, partitions: tuple[int, ...] | None
) -> Iterator[SignalPair]:
    yield from _equal_pairs(samples, "exact")
    yield from _equal_pairs(samples, "group")
    yield from _image_pairs(samples, request.image_threshold, partitions)
    yield from _text_pairs(samples, request.text_threshold, partitions)


def _text_pairs(
    samples: tuple[TrainingSample, ...], threshold: int, partitions: tuple[int, ...] | None
) -> Iterator[SignalPair]:
    values = [
        (index, value)
        for index, sample in enumerate(samples)
        if (value := sample.text_hash) is not None
    ]
    for left, right, distance in _hash_pairs(values, threshold, partitions):
        left_sample, right_sample = samples[values[left][0]], samples[values[right][0]]
        if left_sample.file.sha256 and left_sample.file.sha256 == right_sample.file.sha256:
            continue
        if not _text_confirmation(left_sample, right_sample):
            continue
        yield (
            values[left][0],
            values[right][0],
            "text",
            distance,
            (
                f"64-bit text simhash Hamming distance <= {threshold}; "
                "Unicode NFKC/casefold, whitespace and punctuation removed"
            ),
        )


def _text_confirmation(left: TrainingSample, right: TrainingSample) -> bool:
    return not (
        left.text_template_hash is not None
        and right.text_template_hash is not None
        and left.text_content_hash is not None
        and right.text_content_hash is not None
        and left.text_template_hash == right.text_template_hash
        and left.text_content_hash != right.text_content_hash
    )


def leakage_report(samples: tuple[TrainingSample, ...], split: SplitSet) -> LeakageReport:
    """Measure direct cross-partition signals, preserving older snapshots without text hashes."""
    assignments: dict[str, SplitName] = {member.sample_id: member.split for member in split.members}
    partitions = tuple(("train", "val", "test").index(assignments[s.file.id]) for s in samples)
    pairs: list[LeakagePair] = []
    for left, right, kind, distance, detail in _signal_pairs(samples, split.request, partitions):
        if kind == "text" and split.algorithm_version == "1.2-primary-no-text":
            continue
        left_id, right_id = samples[left].file.id, samples[right].file.id
        if assignments[left_id] != assignments[right_id]:
            pairs.append(
                LeakagePair(
                    kind=kind,
                    left_id=left_id,
                    right_id=right_id,
                    left_split=assignments[left_id],
                    right_split=assignments[right_id],
                    distance=distance,
                    detail=detail,
                )
            )
    return LeakageReport(
        split_set_id=split.id,
        dataset_id=split.dataset_id,
        version_id=split.version_id,
        sample_count=len(samples),
        checked_signals=("exact", "image", "text", "group"),
        pairs=tuple(sorted(pairs, key=lambda pair: (pair.kind, pair.left_id, pair.right_id))),
    ).model_copy(
        update={"checked_signals": ("exact", "image", "group")}
        if split.algorithm_version == "1.2-primary-no-text"
        else {}
    )
