# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Explicit local tariffs, usable only for the configured loopback model transport."""

from decimal import Decimal

from datakeel.core.errors import ValidationError
from datakeel.core.harness_pricing import ModelPrice
from datakeel.core.provider_settings import provider_settings
from datakeel.core.settings import Settings
from datakeel.http.provider_transport import local_openai


def local_price(model: str, settings: Settings) -> ModelPrice | None:
    """Default local inference to zero USD; preserve an explicitly configured local tariff."""
    if not local_openai(settings):
        return None
    configured = provider_settings(settings).local_model_prices.get(model)
    if configured is not None:
        if configured.model != model or configured.provider != "openai":
            message = "Local tariff identity must match its model and the openai provider"
            raise ValidationError(message)
        return configured
    return ModelPrice(
        model=model,
        provider="openai",
        input=Decimal(0),
        output=Decimal(0),
        cache_read=Decimal(0),
        cache_write=Decimal(0),
        source="local-loopback-zero-provider-charge-excludes-hardware-and-energy",
    )
