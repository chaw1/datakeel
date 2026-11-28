# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Conservative recursive Golden sanitization, including JSON hidden inside strings."""

import json
import re
from collections.abc import Sequence

from pydantic import JsonValue, TypeAdapter

from datakeel.core.models import BoundaryModel
from datakeel.core.pii import detect_pii, redact_pii
from datakeel.core.pii_credentials import label_kind

_CANARY = re.compile(r"(?i)d\s*k\s*c\s*_\s*(?:[0-9a-f]\s*){16,24}")
_FRAGMENT = re.compile(r"(?i)(?:[0-9a-f][ \t\r\n]*){16,}")
_URL = re.compile(r"(?i)\b(?:https?|s3|file|ssh|postgres(?:ql)?|mysql)://[^\s\"'<>]+")
_PATH = re.compile(r"(?i)(?:[a-z]:[\\/]|\\\\|(?<![\w/])(?:~?/|\.{1,2}/))[^\s\"'<>\uFF0C\u3002;]+")
_JSON = TypeAdapter(JsonValue)
_PRIVATE_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
    re.DOTALL,
)
_PRIVATE_LABEL = re.compile(
    r"(?i)^(?:authorization|proxy.authorization|cookie|set.cookie|credentials?|"
    r"username|user_name|full_name|email|address|private.?key)$"
)


def _private_label(label: str | None) -> bool:
    return label is not None and (
        label_kind(label) is not None or _PRIVATE_LABEL.fullmatch(label) is not None
    )


class GoldenReplacement(BoundaryModel):
    """Bind a source resource to a generated fixture placeholder before redaction."""

    original: str
    replacement: str


class GoldenRedactor:
    """Keep discovered secrets private and scrub every exported key and scalar value."""

    def __init__(self, replacements: Sequence[GoldenReplacement] = ()) -> None:
        """Use longest identity replacements first to avoid partial substitutions."""
        self.replacements = sorted(replacements, key=lambda item: -len(item.original))
        self.secrets: set[str] = set()

    def collect(self, value: JsonValue, label: str | None = None) -> None:
        """Remember detected values so an unlabelled later repetition is also removed."""
        if isinstance(value, str):
            self.secrets.update(value[m.start : m.end] for m in detect_pii(value, label=label))
            if _private_label(label):
                self.secrets.add(value)
            decoded = self._decoded(value)
            if decoded is not None:
                self.collect(decoded)
        elif isinstance(value, list):
            for item in value:
                self.collect(item, label)
        elif isinstance(value, dict):
            for key, item in value.items():
                self.collect(key)
                self.collect(item, key)
        elif _private_label(label):
            self.secrets.add(str(value))

    @staticmethod
    def _decoded(value: str) -> JsonValue:
        if value.lstrip().startswith(("{", "[")):
            try:
                return _JSON.validate_json(value)
            except ValueError:
                return None
        return None

    def text(self, value: str, label: str | None = None) -> str:
        """Remove shared PII shapes, labelled secrets, canaries and all absolute paths."""
        decoded = self._decoded(value)
        if decoded is not None:
            return json.dumps(self.value(decoded), ensure_ascii=False)
        for item in self.replacements:
            if item.original:
                value = value.replace(item.original, item.replacement)
        for secret in sorted(self.secrets, key=len, reverse=True):
            if len(secret) >= 4:  # noqa: PLR2004 - short common words are not global secrets
                value = value.replace(secret, "[REDACTED]")
        safe = redact_pii(value, replacement="[REDACTED]", label=label)
        for pattern in (_PRIVATE_BLOCK, _CANARY, _FRAGMENT, _URL, _PATH):
            safe = pattern.sub("[REDACTED]", safe)
        return safe

    def value(self, value: JsonValue, label: str | None = None) -> JsonValue:
        """Sanitize nested containers and credential-labelled non-string values as well."""
        if _private_label(label):
            return "[REDACTED]"
        if isinstance(value, str):
            return self.text(value, label)
        if isinstance(value, list):
            return [self.value(item, label) for item in value]
        if isinstance(value, dict):
            result: dict[str, JsonValue] = {}
            for key, item in value.items():
                safe_key = self.text(key)
                # Never silently discard two private keys that redact to the same value.
                while safe_key in result:
                    safe_key += "_"
                result[safe_key] = self.value(item, key)
            return result
        return value
