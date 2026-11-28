# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Validate the public Parquet option contract without installing its optional reader."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from datakeel.delivery.audit_models import AuditRequest, ParquetAuditOptions


@pytest.mark.parametrize(
    "parameters",
    [
        {"text_column": "body", "path_column": "file"},
        {"text_column": "body", "label_column": "body"},
        {"group_column": "  "},
        {"max_records": 0},
        {"max_decoded_bytes": -1},
        {"unknown_field": "body"},
    ],
)
def test_invalid_options_rejected(parameters: dict[str, object]) -> None:
    """Invalid limits and ambiguous role assignments fail before loading a dataset."""
    with pytest.raises(ValidationError):
        ParquetAuditOptions.model_validate(parameters)


def test_default_limits_and_immutable_options() -> None:
    """The public caps are inclusive, positive and explicit in the typed contract."""
    options = ParquetAuditOptions()
    assert options.max_records == 10_000
    assert options.max_decoded_bytes == 64 * 1024 * 1024
    with pytest.raises(ValidationError, match="frozen"):
        options.max_records = 1


def test_other_formats_reject_parquet_options(tmp_path: Path) -> None:
    """An explicit Parquet limit cannot be silently ignored by the JSONL importer."""
    with pytest.raises(ValidationError):
        AuditRequest(path=tmp_path, format="jsonl", parquet=ParquetAuditOptions(max_records=2))
