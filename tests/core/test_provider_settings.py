# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Provider flags extend runtime settings while preserving frozen migration configuration."""

import pytest

from datakeel.core.provider_settings import ProviderSettings, provider_settings
from datakeel.core.settings import Settings


def test_provider_settings_when_environment_changes_keep_explicit_base_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """New flags read their standard prefix without replacing an explicit model endpoint."""
    monkeypatch.setenv("DATAKEEL_PROMPT_CACHING", "false")
    monkeypatch.setenv("DATAKEEL_OPENAI_PROMPT_CACHE_KEY", "true")
    base = Settings(openai_base_url="https://fixture.invalid/v1")
    configured = provider_settings(base)
    assert configured.prompt_caching is False
    assert configured.openai_prompt_cache_key is True
    assert configured.openai_base_url == base.openai_base_url
    assert "prompt_caching" not in Settings.model_fields


def test_provider_settings_when_explicit_preserves_validated_subclass() -> None:
    """Explicit per-call flags take precedence over environment reloading."""
    configured = ProviderSettings(prompt_caching=False, openai_prompt_cache_key=True)
    assert provider_settings(configured) is configured
