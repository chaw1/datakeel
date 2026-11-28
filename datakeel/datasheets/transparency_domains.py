# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Prepare source domain disclosures entirely from the provider's frozen volume inventory."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from datakeel.core.errors import ValidationError
from datakeel.core.release_evidence_facts import EvidenceFact, ProviderField

if TYPE_CHECKING:
    from datakeel.core.release_evidence_facts import CrawlInventory

_DNS_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_MAX_HOST_LENGTH = 253
_HOST = re.compile(rf"(?:{_DNS_LABEL}\.)+[a-z]{{2,63}}")
_PRIVATE_SUFFIXES = (
    ".localhost",
    ".localdomain",
    ".internal",
    ".local",
    ".lan",
    ".home",
    ".corp",
    ".intranet",
    ".arpa",
    ".onion",
    ".invalid",
    ".test",
)
_PUBLIC_PATH = re.compile(r"(?:/[A-Za-z0-9._~-]+)*/?")
_SME_DOMAIN_CAP = 1000


def validate_public_url(value: str) -> None:
    """Accept canonical HTTPS document addresses without credentials or locator parameters."""
    url = urlsplit(value)
    host = url.hostname or ""
    if (
        not _HOST.fullmatch(host)
        or host.endswith(_PRIVATE_SUFFIXES)
        or len(host) > _MAX_HOST_LENGTH
        or not _PUBLIC_PATH.fullmatch(url.path)
        or any(segment in {".", ".."} for segment in url.path.split("/"))
        or value != f"https://{host}{url.path}"
    ):
        msg = "Unsafe public source URL"
        raise ValidationError(msg)


def ranked_domains(
    inventory: CrawlInventory | None, digest: str | None, approved_urls: tuple[str, ...]
) -> EvidenceFact:
    """Return the top volume-ranked approved origins, or disclose an incomplete denominator."""
    field = ProviderField.WEB_TOP_DOMAINS
    gap = EvidenceFact(
        fact_id=f"provider.{field}",
        field=field,
        status="missing",
        source="declaration.json",
        evidence_sha256=digest,
        reason="Complete domain inventory and denominator required.",
    )
    if inventory is None:
        return gap
    domains = inventory.domains
    if (
        len({item.domain for item in domains}) != len(domains)
        or len(domains) > inventory.total_domains
    ):
        msg = "Inconsistent domain inventory"
        raise ValidationError(msg)
    for item in domains:
        validate_public_url(f"https://{item.domain}")
        if not _HOST.fullmatch(item.domain):
            msg = "A crawl inventory entry must be a domain name"
            raise ValidationError(msg)
    if len(domains) != inventory.total_domains:
        return gap
    # Ceil the fractional count, so a small non-empty population discloses at least one domain.
    divisor = 20 if inventory.sme else 10
    count = (inventory.total_domains + divisor - 1) // divisor
    if inventory.sme:
        count = min(count, _SME_DOMAIN_CAP)
    ordered = sorted(domains, key=lambda item: (-item.collected_bytes, item.domain))
    selection = [item.domain for item in ordered[:count]]
    approved = set(approved_urls)
    if any(f"https://{host}" not in approved for host in selection):
        msg = "Ranked domain lacks independent publication approval"
        raise ValidationError(msg)
    return EvidenceFact(
        fact_id=f"provider.{field}",
        field=field,
        status="declared",
        value=[*selection],
        source="declaration.json",
        evidence_sha256=digest,
    )
