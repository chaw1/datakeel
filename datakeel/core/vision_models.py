# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Bounded, content-free evidence records and ephemeral visual model inputs."""

import base64
import binascii
import hashlib
from typing import Annotated, Literal, Self

from pydantic import (
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

from datakeel.core.models import AssetRef, BoundaryModel

MAX_IMAGES = 4
MAX_IMAGE_EDGE = 512
MAX_THUMBNAIL_BYTES = 64 * 1024
MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_SOURCE_PIXELS = 16 * 1024 * 1024
AssetId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]


class InspectImageSamplesParams(BoundaryModel):
    """Select owned file identities, never paths, URLs or caller-supplied privileges."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    dataset_id: AssetId
    file_ids: tuple[AssetId, ...] = Field(min_length=1, max_length=MAX_IMAGES)

    @field_validator("file_ids")
    @classmethod
    def unique_files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Reject duplicate selections instead of spending the visual allowance twice."""
        if len(set(value)) != len(value):
            msg = "Image file IDs must be unique"
            raise ValueError(msg)
        return value


class ThumbnailMetadata(BoundaryModel):
    """Describe re-encoded pixels without original metadata or storage locations."""

    media_type: Literal["image/jpeg"] = "image/jpeg"
    width: int = Field(ge=1, le=MAX_IMAGE_EDGE)
    height: int = Field(ge=1, le=MAX_IMAGE_EDGE)
    byte_length: int = Field(ge=1, le=MAX_THUMBNAIL_BYTES)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ImageBlock(BoundaryModel):
    """Hold an ephemeral thumbnail; raw pixels never enter model dumps or reprs."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    asset_ref: AssetRef
    thumbnail: ThumbnailMetadata
    data: SecretStr = Field(exclude=True, repr=False)

    @model_validator(mode="after")
    def bounded_payload(self) -> Self:
        """Validate encoding and byte limits without echoing payloads in errors."""
        encoded = self.data.get_secret_value()
        if len(encoded) > 4 * ((MAX_THUMBNAIL_BYTES + 2) // 3):
            msg = "Visual payload exceeds the thumbnail limit"
            raise ValueError(msg)
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as error:
            msg = "Visual payload must be base64 JPEG data"
            raise ValueError(msg) from error
        if (
            len(content) != self.thumbnail.byte_length
            or len(content) > MAX_THUMBNAIL_BYTES
            or not content.startswith(b"\xff\xd8")
            or not content.endswith(b"\xff\xd9")
            or hashlib.sha256(content).hexdigest() != self.thumbnail.sha256
        ):
            msg = "Visual payload does not match bounded JPEG metadata"
            raise ValueError(msg)
        return self

    @property
    def tokens(self) -> int:
        """Reserve a conservative fixed overhead plus 32 tokens per 32-pixel tile."""
        return (
            1024 + ((self.thumbnail.width + 31) // 32) * ((self.thumbnail.height + 31) // 32) * 32
        )


class ImageSampleEvidence(BoundaryModel):
    """Retain corrected dimensions and a safe per-file failure category."""

    asset_ref: AssetRef
    source_sha256: str | None = None
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    thumbnail: ThumbnailMetadata | None = None
    error: Literal["image_unavailable", "image_decode_error", "image_limit_exceeded"] | None = None


class ImageInspection(BoundaryModel):
    """Record the bounded batch independently of transient visual bytes."""

    dataset_id: AssetId
    samples: tuple[ImageSampleEvidence, ...] = Field(min_length=1, max_length=MAX_IMAGES)


class ImageInspectionResult(BoundaryModel):
    """Publish the precise inspection output schema in the ontology registry."""

    function: Literal["inspect_image_samples"] = "inspect_image_samples"
    asset_refs: list[AssetRef]
    data: ImageInspection
