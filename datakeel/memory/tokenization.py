# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Literal memory tokens shared by vocabulary normalization and retrieval."""

import re

TOKEN_PATTERN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f]+|[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Keep identifiers, Chinese bigrams and isolated Chinese characters searchable."""
    result: list[str] = []
    for match in TOKEN_PATTERN.findall(text.lower()):
        if match.isascii() or len(match) == 1:
            result.append(match)
        else:
            result.extend(match[index : index + 2] for index in range(len(match) - 1))
    return result
