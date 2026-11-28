# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Check the shared legal, portable subset of generated one-table fixtures."""

import math
from datetime import date, datetime

from datakeel.core.metric_models import Scalar
from datakeel.core.metric_verify_models import FixtureColumn, FixtureProfile, FixtureRows

INTEGER_MIN = -(2**31)
INTEGER_MAX = 2**31 - 1


def _canonical_date(value: str, kind: str) -> bool:
    try:
        if kind == "timestamp":
            parsed = datetime.fromisoformat(value)
            return parsed.tzinfo is None and parsed.isoformat(sep=" ", timespec="seconds") == value
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def valid_value(column: FixtureColumn, value: Scalar) -> bool:
    """Check the physical type, nullability and inclusive numeric CHECK bounds."""
    if value is None:
        return column.nullable
    if column.kind == "boolean":
        return isinstance(value, bool)
    if column.kind == "text":
        return isinstance(value, str) and "\x00" not in value
    if column.kind in {"date", "timestamp"}:
        return isinstance(value, str) and _canonical_date(value, column.kind)
    return _valid_number(column, value)


def _valid_number(column: FixtureColumn, value: Scalar) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    if column.kind == "integer" and not (
        isinstance(value, int) and INTEGER_MIN <= value <= INTEGER_MAX
    ):
        return False
    if column.kind == "real" and not (isinstance(value, float) and math.isfinite(value)):
        return False
    return (column.minimum is None or value >= column.minimum) and (
        column.maximum is None or value <= column.maximum
    )


def _keys(profile: FixtureProfile) -> tuple[tuple[str, ...], ...]:
    simple = tuple((column.name,) for column in profile.columns if column.unique)
    keys = (profile.primary_key,) if profile.primary_key else ()
    return keys + profile.unique_keys + simple


def validate_profile(profile: FixtureProfile) -> None:
    """Fail closed on constraints outside this portable fixture vocabulary."""
    if profile.unsupported_constraints:
        msg = f"Unsupported fixture constraints: {', '.join(profile.unsupported_constraints)}"
        raise ValueError(msg)
    names = {col.name for col in profile.columns}
    if not names or len(names) != len(profile.columns):
        msg = "Fixture column names must be nonempty and distinct"
        raise ValueError(msg)
    for key in _keys(profile):
        if not key or len(set(key)) != len(key) or not set(key) <= names:
            msg = f"Invalid fixture key: {key}"
            raise ValueError(msg)
    for column in profile.columns:
        bounds = [value for value in (column.minimum, column.maximum) if value is not None]
        if bounds and (
            column.kind not in {"integer", "real"} or not all(math.isfinite(x) for x in bounds)
        ):
            msg = f"Unsupported CHECK bounds on {column.name}"
            raise ValueError(msg)


def key_indices(profile: FixtureProfile) -> tuple[tuple[int, ...], ...]:
    """Resolve physical key names to indices in a positional fixture row."""
    names = [col.name for col in profile.columns]
    return tuple(tuple(names.index(name) for name in key) for key in _keys(profile))


def conflicts(row: tuple[Scalar, ...], prior: FixtureRows, key: tuple[int, ...]) -> bool:
    """Model SQL UNIQUE, where a key containing any NULL can occur repeatedly."""
    values = tuple(row[index] for index in key)
    return None not in values and any(all(old[i] == row[i] for i in key) for old in prior)


def validate_rows(profile: FixtureProfile, rows: FixtureRows) -> None:
    """Validate shape, types, CHECKs, NOT NULL, composite primary and unique keys."""
    validate_profile(profile)
    keys = key_indices(profile)
    for ordinal, row in enumerate(rows):
        if len(row) != len(profile.columns):
            msg = "Fixture row width differs from the declared profile"
            raise ValueError(msg)
        for column, value in zip(profile.columns, row, strict=True):
            if not valid_value(column, value) or (
                value is None and column.name in profile.primary_key
            ):
                msg = (
                    f"Fixture value outside declared domain at row {ordinal}, column {column.name}"
                )
                raise ValueError(msg)
        if any(conflicts(row, rows[:ordinal], key) for key in keys):
            msg = f"Fixture violates a unique or primary key at row {ordinal}"
            raise ValueError(msg)
