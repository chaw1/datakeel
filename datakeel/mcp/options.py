# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Frozen gateway configuration and explicit context-sized tool collections."""

from typing import Literal

from pydantic import Field

from datakeel.actions.parameters import PARAMETER_TYPES
from datakeel.core.models import BoundaryModel
from datakeel.ontology.functions import PARAMETER_MODELS
from datakeel.ontology.tool_refs import production_tool

Profile = Literal["readonly", "delivery", "governance", "production", "all"]

OBSERVATION_TOOLS = frozenset(
    {"get_plan_status", "list_pending_plans", "list_workflows", "get_workflow_run"}
)
COMMON_TOOLS = OBSERVATION_TOOLS | {"tool_search", "list_datasets", "search_memories"}
DELIVERY_TOOLS = frozenset(
    {
        "search_files",
        "get_quality",
        "get_report",
        "get_lineage",
        "annotation_quality",
        "annotation_precedents",
        "training_distribution",
        "training_leakage",
        "get_training_quality",
        "publish_release",
        "export_dataset",
        "generate_datasheet",
        "publish_datasheet",
        "annotation_acceptance",
    }
)
GOVERNANCE_TOOLS = frozenset(
    {
        "get_quality",
        "get_report",
        "get_lineage",
        "search_files",
        "query_evidence",
        "find_evidence_refs",
        "get_evidence",
        "explain_sample",
        "query_kg",
        "explain_relation",
        "run_kg_extraction",
        "list_metrics",
        "explain_metric",
        "impact_of",
        "query_standard_coverage",
        "list_standard_usage",
        "list_quality_rules",
        "get_table_quality",
        "annotation_quality",
        "annotation_precedents",
        "get_training_quality",
        "decide_assertions",
        "quarantine_files",
        "unquarantine_files",
        "save_metadata",
        "generate_datasheet",
        "create_quality_rule",
        "update_quality_rule",
        "run_quality_rule",
        "change_quality_issue",
    }
)
# Indirect/global identities cannot be safely narrowed using a dataset argument alone.
DATASET_TOOLS = COMMON_TOOLS | frozenset(
    {
        "get_trace_tree",
        "find_evidence_refs",
        "search_files",
        "get_quality",
        "get_report",
        "query_kg",
        "annotation_quality",
        "annotation_precedents",
        "get_training_quality",
        "training_distribution",
        "training_leakage",
        "write_memory",
        "quarantine_files",
        "unquarantine_files",
        "delete_files",
        "create_version_from_selection",
        "save_metadata",
        "run_pipeline",
        "run_kg_extraction",
        "publish_release",
        "export_dataset",
        "generate_datasheet",
        "publish_datasheet",
        "clean_training_data",
        "annotation_acceptance",
    }
)
SELECTION_TOOLS = frozenset(
    {"quarantine_files", "unquarantine_files", "delete_files", "create_version_from_selection"}
)


class GatewayOptions(BoundaryModel):
    """Narrow discovery and invocation without accepting protocol-supplied privileges."""

    profile: Profile = "all"
    dataset_id: str | None = Field(default=None, min_length=1, max_length=128)

    def allows(self, name: str) -> bool:
        """Select only known reads/preparations and apply the dataset-safe intersection."""
        if self.dataset_id is not None and name not in DATASET_TOOLS:
            return False
        if self.profile == "all":
            return True
        if name in COMMON_TOOLS:
            return True
        if self.profile == "readonly":
            return name in PARAMETER_MODELS or name in {"find_evidence_refs", "get_trace_tree"}
        if self.profile == "production":
            return production_tool(name)
        return name in (DELIVERY_TOOLS if self.profile == "delivery" else GOVERNANCE_TOOLS)


def is_read_only(name: str) -> bool:
    """Keep preparation and explicit memory writes out of read-only annotations."""
    return name not in PARAMETER_TYPES and name not in {"write_memory", "update_memory"}
