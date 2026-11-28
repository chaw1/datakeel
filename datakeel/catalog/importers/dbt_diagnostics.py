# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Render bounded dbt conversion reasons in the import report's notes."""

import hashlib
from enum import Enum

from datakeel.core.catalog_identity import catalog_id

MAX_METRIC_NOTES = 100
_MAX_NOTE_LENGTH = 512
# Reserve half the note for the code and repair. An ID has one spelling across blockers.
_MAX_ID_LENGTH = _MAX_NOTE_LENGTH // 2


class MetricIssue(Enum):
    """Pair a stable reason code (the lower-case member name) with a repair step."""

    UNSUPPORTED_METRIC_TYPE = (
        "Keep this metric in dbt, or publish a separate simple metric over one measure."
    )
    UNSUPPORTED_FILTER = (
        "Apply the filter in a dbt model and point a simple metric at that filtered model."
    )
    UNRESOLVED_MEASURE = (
        "Set type_params.measure to the name of a measure declared in an imported semantic model."
    )
    AMBIGUOUS_MEASURE = (
        "Give the intended measure a unique name across semantic models and update the reference."
    )
    UNRESOLVED_TABLE = "Include the semantic model's backing relation in the manifest."
    AMBIGUOUS_TABLE = "Bind the semantic model to one imported relation containing both fields."
    MISSING_OWNER = "Set meta.owner on the metric or its semantic model."
    MISSING_TIME_FIELD = (
        "Set agg_time_dimension on the measure or in semantic model defaults "
        "to the name of a declared time dimension."
    )
    UNSUPPORTED_TIME_FIELD = (
        "Declare one matching time dimension with day, month, quarter, or year granularity."
    )
    MISSING_PHYSICAL_COLUMN = (
        "Match the measure and time dimension to exact column names in the backing model's "
        "columns or its catalog.json entry."
    )
    NON_COLUMN_EXPRESSION = (
        "Reference one exact column name. For a calculation, materialize it as a dbt column first."
    )
    UNSUPPORTED_AGGREGATION = (
        "Use sum, count, avg, min, max, or count_distinct without agg_params "
        "if it preserves the intended aggregation. Otherwise keep the metric in dbt."
    )
    TIME_SPINE = "Keep the time-spine join in dbt or model the required dates upstream."
    NON_ADDITIVE = "Keep the non-additive measure in dbt or model its selection rule upstream."
    UNSUPPORTED_NULL_FILL = "Apply the null-filling rule in dbt before importing a simple measure."

    def note(self, unique_id: str) -> str:
        """Preserve the complete repair and a distinguishable identity in a single line."""
        prefix = "dbt metric "
        suffix = f" [{self.name.lower()}] {self.value}"
        identity = catalog_id(unique_id)
        if len(identity) > _MAX_ID_LENGTH:
            digest = hashlib.sha256(unique_id.encode()).hexdigest()
            marker = f"#{digest}"
            identity = identity[: _MAX_ID_LENGTH - len(marker)] + marker
        return prefix + identity + suffix
