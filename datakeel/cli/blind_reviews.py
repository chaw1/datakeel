# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Separate a reviewer's anonymous slots from the evaluator's frozen region identities."""

import hmac
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, RootModel

from datakeel.core.hard_example_models import (
    MAX_BUDGET,
    STRATEGIES,
    HardExampleReport,
    HardExampleReview,
    HardExampleReviews,
)
from datakeel.core.models import BoundaryModel
from datakeel.core.vector_models import Digest

_MAX_ROWS = MAX_BUDGET * len(STRATEGIES)


class BlindSlot(BoundaryModel):
    """Leave all reviewer-supplied fields explicitly unanswered."""

    slot: Digest
    error_id: Literal[""] = ""
    review_ms: None = None
    cost_nanos: None = None


class BlindTemplate(BoundaryModel):
    """The only identifiers embedded in an HTML review pack are opaque slots and the seal."""

    schema_version: Literal["blind-1"] = "blind-1"
    selection_digest: Digest
    rows: tuple[BlindSlot, ...] = Field(max_length=_MAX_ROWS)


def _bindings(report: HardExampleReport) -> dict[str, tuple[str, str]]:
    # Keep the request digest on the evaluator's side. The public selection seal and a
    # guessable sequence of region IDs alone must reveal neither slot values nor ordering.
    key = bytes.fromhex(report.request_digest)
    prefix = b"datakeel.blind-1\0" + bytes.fromhex(report.selection_digest)
    selected = {
        (pick.region_id, pick.content_revision)
        for group in report.strategies
        for pick in group.picks
    }
    bindings = {
        hmac.digest(key, prefix + bytes.fromhex(revision) + region.encode(), "sha256").hex(): (
            region,
            revision,
        )
        for region, revision in selected
    }
    if len(bindings) != len(selected):
        message = "Blind review slots must be distinct"
        raise ValueError(message)
    return bindings


def blind_template(report: HardExampleReport) -> tuple[BlindTemplate, tuple[str, ...]]:
    """Return the public blank form and a separate, private image assembly order."""
    bindings = _bindings(report)
    order = sorted(bindings)
    template = BlindTemplate(
        selection_digest=report.selection_digest,
        rows=tuple(BlindSlot(slot=slot) for slot in order),
    )
    return template, tuple(bindings[slot][0] for slot in order)


class _Answer(BoundaryModel):
    slot: Digest
    error_id: str | None
    review_ms: int
    cost_nanos: int


class _BlindReviews(BoundaryModel):
    schema_version: Literal["blind-1"]
    selection_digest: Digest
    rows: tuple[_Answer, ...] = Field(max_length=_MAX_ROWS)


class ReviewDocument(
    RootModel[Annotated[HardExampleReviews | _BlindReviews, Field(discriminator="schema_version")]]
):
    """Accept either complete public JSON reviews or the browser's slot-only download."""

    model_config = ConfigDict(frozen=True, strict=True)

    def resolve(self, report: HardExampleReport) -> HardExampleReviews:
        """Rebind exactly one response per slot before applying the ordinary review contract."""
        document = self.root
        if isinstance(document, HardExampleReviews):
            return document
        bindings = _bindings(report)
        if (
            document.selection_digest != report.selection_digest
            or len(document.rows) != len(bindings)
            or {row.slot for row in document.rows} != bindings.keys()
        ):
            message = "Blind review slots do not match the frozen selection"
            raise ValueError(message)
        return HardExampleReviews(
            schema_version="1",
            selection_digest=report.selection_digest,
            rows=tuple(
                HardExampleReview(
                    region_id=bindings[row.slot][0],
                    content_revision=bindings[row.slot][1],
                    error_id=row.error_id,
                    review_ms=row.review_ms,
                    cost_nanos=row.cost_nanos,
                )
                for row in document.rows
            ),
        )
