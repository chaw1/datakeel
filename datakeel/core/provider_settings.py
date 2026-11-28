# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Extend runtime provider configuration without modifying frozen migration defaults."""

from pydantic import Field

from datakeel.core.harness_pricing import ModelPrice
from datakeel.core.settings import Settings


class ProviderSettings(Settings):
    """Inherit the single configuration boundary and add process-local cache switches."""

    prompt_caching: bool = True
    openai_prompt_cache_key: bool = False
    local_model_prices: dict[str, ModelPrice] = Field(default_factory=dict[str, ModelPrice])


def provider_settings(settings: Settings) -> ProviderSettings:
    """Keep explicit values and read new environment fields at the model transport boundary."""
    if isinstance(settings, ProviderSettings):
        return settings
    return ProviderSettings.model_validate(settings.model_dump())
