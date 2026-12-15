# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Build MCP tool schemas from the same immutable domain argument models."""

from datakeel.actions.parameters import PARAMETER_TYPES
from datakeel.actions.production_language import PRODUCTION_LANGUAGE
from datakeel.core.agent_models import ToolDefinition
from datakeel.core.ask_models import ASK_DATA_DESCRIPTION
from datakeel.core.llm_data_governance import TRAINING_QUALITY_DESCRIPTION
from datakeel.core.models import JsonDocument
from datakeel.mcp.local_tools import local_tool_definitions
from datakeel.mcp.options import GatewayOptions
from datakeel.ontology.function_language import PRECEDENT_TOOL_DESCRIPTIONS
from datakeel.ontology.functions import PARAMETER_MODELS
from datakeel.ontology.standard_functions import STANDARD_TOOL_DESCRIPTIONS
from datakeel.ontology.training_functions import TRAINING_TOOL_DESCRIPTIONS


def tool_definitions(options: GatewayOptions | None = None) -> list[ToolDefinition]:
    """Describe registered reads and prepare-only actions; approval and execution stay human."""
    policy = options or GatewayOptions()
    models = {**PARAMETER_MODELS, **PARAMETER_TYPES}
    definitions = [
        ToolDefinition(
            name=name,
            description=_description(name),
            parameters=JsonDocument.model_validate(model.model_json_schema()),
        )
        for name, model in models.items()
    ] + local_tool_definitions(policy)
    return [item for item in definitions if policy.allows(item.name)]


def _description(name: str) -> str:
    descriptions = {
        **PRECEDENT_TOOL_DESCRIPTIONS,
        **STANDARD_TOOL_DESCRIPTIONS,
        **TRAINING_TOOL_DESCRIPTIONS,
        "get_training_quality": TRAINING_QUALITY_DESCRIPTION,
    }
    if name in descriptions:
        return descriptions[name]
    if name == "ask_data":
        return ASK_DATA_DESCRIPTION
    if name in PARAMETER_TYPES:
        base = f"Prepare {name}; return a frozen impact plan without executing it."
        language = PRODUCTION_LANGUAGE.get(name)
        return base + (" " + "; ".join(language) if language else "")
    return f"Read {name} without changing dataset contents."
