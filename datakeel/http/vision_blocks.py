# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Prepare bounded metadata-free thumbnails and portable provider content blocks."""

import base64
import hashlib
import warnings
from io import BytesIO
from pathlib import Path

from PIL import Image
from pydantic import SecretStr

from datakeel.core.agent_models import ChatMessage
from datakeel.core.models import AssetRef
from datakeel.core.transcription_errors import TranscriptionUnavailableError
from datakeel.core.vision_models import (
    MAX_IMAGE_EDGE,
    MAX_SOURCE_BYTES,
    MAX_SOURCE_PIXELS,
    MAX_THUMBNAIL_BYTES,
    ImageBlock,
    ImageSampleEvidence,
    ThumbnailMetadata,
)
from datakeel.transcription.images import normalize_image


def _thumbnail(content: bytes) -> tuple[bytes, int, int]:
    with Image.open(BytesIO(content)) as source:
        source.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
        while True:
            output = BytesIO()
            source.save(output, format="JPEG", quality=80)
            encoded = output.getvalue()
            if len(encoded) <= MAX_THUMBNAIL_BYTES:
                return encoded, source.width, source.height
            source.thumbnail((max(1, source.width // 2), max(1, source.height // 2)))


def inspect_thumbnail(path: Path, ref: AssetRef) -> tuple[ImageSampleEvidence, ImageBlock | None]:
    """Decode only an authorized materialized object, with byte and pixel bounds first."""
    try:
        with path.open("rb") as source:
            content = source.read(MAX_SOURCE_BYTES + 1)
        if len(content) > MAX_SOURCE_BYTES:
            return ImageSampleEvidence(asset_ref=ref, error="image_limit_exceeded"), None
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as header:
                if (
                    header.width * header.height > MAX_SOURCE_PIXELS
                    or getattr(header, "n_frames", 1) != 1
                ):
                    return ImageSampleEvidence(asset_ref=ref, error="image_limit_exceeded"), None
            normalized = normalize_image(content)
        encoded, width, height = _thumbnail(normalized.png)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return ImageSampleEvidence(asset_ref=ref, error="image_limit_exceeded"), None
    except (OSError, ValueError, TranscriptionUnavailableError):
        return ImageSampleEvidence(asset_ref=ref, error="image_decode_error"), None
    metadata = ThumbnailMetadata(
        width=width,
        height=height,
        byte_length=len(encoded),
        sha256=hashlib.sha256(encoded).hexdigest(),
    )
    return (
        ImageSampleEvidence(
            asset_ref=ref,
            source_sha256=normalized.image_hash,
            width=normalized.width,
            height=normalized.height,
            thumbnail=metadata,
        ),
        ImageBlock(
            asset_ref=ref,
            thumbnail=metadata,
            data=SecretStr(base64.b64encode(encoded).decode("ascii")),
        ),
    )


def message_content(message: ChatMessage) -> str | list[str | dict[str, object]]:
    """Use the SDKs' shared image_url convention; Anthropic converts data URIs natively."""
    if not message.images:
        return message.content
    blocks: list[str | dict[str, object]] = [{"type": "text", "text": message.content}]
    for block in message.images:
        blocks.extend(
            [
                {"type": "text", "text": "Image asset: " + block.asset_ref.model_dump_json()},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": "data:image/jpeg;base64," + block.data.get_secret_value(),
                        "detail": "low",
                    },
                },
            ]
        )
    return blocks
