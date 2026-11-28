# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check Croissant source locators as data without resolving JSON-LD or contacting any host."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from datakeel.core.errors import ValidationError
from datakeel.datasheets.transparency_domains import validate_public_url

if TYPE_CHECKING:
    from pydantic import JsonValue

    from datakeel.core.models import JsonDocument

_LOCATORS = frozenset(
    {
        "@id",
        "url",
        "contenturl",
        "downloadurl",
        "accessurl",
        "landingpage",
        "sameas",
        "thumbnailurl",
        "embedurl",
    }
)
_URN = re.compile(r"urn:(?:datakeel|uuid|sha256):[A-Za-z0-9_][A-Za-z0-9:._-]*")
_PATH = re.compile(r"(?:[a-zA-Z0-9._~/-]|%[0-9A-Fa-f]{2})+")
_UNSAFE = "Unsafe Croissant source locator"


def _path_components(path: str) -> None:
    if not _PATH.fullmatch(path):
        raise ValidationError(_UNSAFE)
    decoded = unquote(path, encoding="utf-8", errors="strict")
    # Datakeel encodes each original dataset/file ID. Re-check decoded components
    # so UTF-8 names and spaces survive without accepting encoded traversal or a second URL.
    if any(part in {"", ".", ".."} for part in decoded.rstrip("/").split("/")) or any(
        not char.isalnum() and char not in "/ ._~+-" for char in decoded
    ):
        raise ValidationError(_UNSAFE)


def _locator(value: str) -> None:
    if _URN.fullmatch(value):
        return
    if value.startswith("#"):
        _path_components(value[1:])
        return
    if not value.startswith("https://"):
        _path_components(value)
        return
    uri = urlsplit(value)
    host = uri.hostname or ""
    validate_public_url(f"https://{host}")
    if value != f"https://{host}{uri.path}":
        raise ValidationError(_UNSAFE)
    if uri.path not in {"", "/"}:
        _path_components(uri.path.removeprefix("/"))


def _term(value: str) -> str:
    return re.split(r"[:/#]", value)[-1].lower()


def _defined_locators(context: JsonValue) -> set[str]:
    # Read only locally defined aliases for known URL properties, without interpreting
    # a remote context. The ordinary Croissant export uses its compact property names.
    if isinstance(context, list):
        return {key for item in context for key in _defined_locators(item)}
    keys: set[str] = set()
    if isinstance(context, dict):
        for key, value in context.items():
            target = value.get("@id") if isinstance(value, dict) else value
            if isinstance(target, str) and _term(target) in _LOCATORS:
                keys.add(key)
    return keys


def _check_value(value: JsonValue) -> None:
    if isinstance(value, str):
        _locator(value)
    elif isinstance(value, list):
        for item in value:
            _check_value(item)
    elif isinstance(value, dict) and set(value) in ({"@id"}, {"@value"}):
        _check_value(next(iter(value.values())))
    else:
        raise ValidationError(_UNSAFE)


def _check_node(node: JsonValue, aliases: set[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _check_node(item, aliases)
    if isinstance(node, dict):
        local_aliases = aliases
        if "@context" in node:
            local_aliases = aliases | _defined_locators(node["@context"])
        for key, value in node.items():
            if key == "@context":
                continue
            if key in local_aliases or _term(key) in _LOCATORS:
                _check_value(value)
            else:
                _check_node(value, local_aliases)


def validate_croissant_links(document: JsonDocument) -> None:
    """Validate publisher source and download addresses independently of public draft approval."""
    _check_node(document.root, set())
