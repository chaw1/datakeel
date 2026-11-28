# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Generate and match canonical resource identifiers without decoding user input."""

import re

from fastmcp.resources.template import FunctionResourceTemplate

from datakeel.core.errors import ValidationError

EVIDENCE_URI_TEMPLATE = (
    "datakeel://datasets/{dataset_id}/versions/{source_version}/evidence/{asset_id}"
)
_SEGMENT = r"(?!\.{1,2}(?:/|$))[A-Za-z0-9._~-]{1,128}"
_URI = re.compile(
    EVIDENCE_URI_TEMPLATE.format(
        dataset_id=f"(?P<dataset_id>{_SEGMENT})",
        source_version=f"(?P<source_version>{_SEGMENT})",
        asset_id=f"(?P<asset_id>{_SEGMENT})",
    )
)


def is_evidence_uri(uri: str) -> bool:
    """Check the raw wire URI before passing protected reads to SDK lookup and tracing."""
    return _URI.fullmatch(uri) is not None


def evidence_uri(dataset_id: str, source_version: str, asset_id: str) -> str:
    """Build a URI only from opaque, single-segment identities."""
    uri = EVIDENCE_URI_TEMPLATE.format(
        dataset_id=dataset_id, source_version=source_version, asset_id=asset_id
    )
    if not is_evidence_uri(uri):
        msg = "Invalid evidence reference identity"
        raise ValidationError(msg)
    return uri


class EvidenceResourceTemplate(FunctionResourceTemplate):
    """Match raw URI segments before the SDK strips fragments or decodes path values."""

    def matches(self, uri: str) -> dict[str, str] | None:
        """Only the exact URI emitted by discovery resolves to a sample."""
        match = _URI.fullmatch(uri)
        return match.groupdict() if match else None
