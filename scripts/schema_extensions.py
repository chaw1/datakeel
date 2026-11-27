# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Apply separately inventoried schema and finite domain-adapter increments."""

import hashlib
from pathlib import Path

from datakeel.core.models import BoundaryModel

EXTENSION = Path("contracts/persistence/we-e2-extension.json")
ADAPTER_EXTENSION = Path("contracts/persistence/pr-a-adapters.json")
REPLAN_EXTENSION = Path("contracts/persistence/pr-b-adapters.json")
VECTOR_CANONICAL = Path("datakeel/persistence/vector_tables.json")


class SchemaExtension(BoundaryModel):
    """Pin individual additions without replacing the pre-existing frozen baseline."""

    vector_canonical_sha256: str
    storage_additions: dict[str, int]
    storage_paths: tuple[str, ...]
    schema_additions: dict[str, int]
    import_exceptions: tuple[str, ...]
    legacy_row_imports: dict[str, dict[str, list[str]]]


class AdapterExtension(BoundaryModel):
    """Bound the read-only harness adapters without granting any schema or Row exemptions."""

    storage_additions: dict[str, int]
    source_limits: dict[str, int]
    storage_paths: tuple[str, ...]
    import_exceptions: tuple[str, ...]


def adapter_extension() -> AdapterExtension:
    """Read the independent PR-A adapter inventory; preserve the frozen E2 artifact."""
    return AdapterExtension.model_validate_json(ADAPTER_EXTENSION.read_bytes())


def replan_extension() -> AdapterExtension:
    """Read the finite PR-B authorization/read increment without schema or Row exemptions."""
    return AdapterExtension.model_validate_json(REPLAN_EXTENSION.read_bytes())


def extension() -> SchemaExtension:
    """Read separately inventoried increments independently from runtime contributions."""
    vector = SchemaExtension.model_validate_json(EXTENSION.read_bytes())
    adapters = adapter_extension()
    replan = replan_extension()
    return vector.model_copy(
        update={
            "storage_additions": {
                **vector.storage_additions,
                **adapters.storage_additions,
                **replan.storage_additions,
            },
            "storage_paths": (
                *vector.storage_paths,
                *adapters.storage_paths,
                *replan.storage_paths,
            ),
            "import_exceptions": (
                *vector.import_exceptions,
                *adapters.import_exceptions,
                *replan.import_exceptions,
            ),
        }
    )


def allowances(increment: SchemaExtension) -> dict[str, int]:
    """Compute finite ratchet increments from the named paths and import edges only."""
    return {
        "storage_lines": sum(increment.storage_additions.values()),
        "storage_files": len(increment.storage_paths),
        "import_exceptions": len(increment.import_exceptions),
        "storage_exceptions": sum(
            "datakeel.storage" in edge for edge in increment.import_exceptions
        ),
    }


def canonical_violations(increment: SchemaExtension) -> list[str]:
    """Fail closed if the separate vector owner oracle drifts."""
    if (
        hashlib.sha256(VECTOR_CANONICAL.read_bytes()).hexdigest()
        != increment.vector_canonical_sha256
    ):
        return ["Frozen vector table-owner artifact changed"]
    return [
        f"Adapter source exceeds its inventoried limit: {path}"
        for path, limit in {
            **adapter_extension().source_limits,
            **replan_extension().source_limits,
        }.items()
        if len(Path(path).read_text().splitlines()) > limit
    ]
