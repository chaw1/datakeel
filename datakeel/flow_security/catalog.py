# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Enforce the same admission order for replay, serial shortcuts and worker calls."""

from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable

    from datakeel.core.agent_models import Conversation, ToolCall, ToolDefinition
    from datakeel.flow_security.dispatch_guard import DispatchGuard


class _Catalog[Database, Context, Outcome](Protocol):
    conversation: Conversation
    core: list[ToolDefinition]
    loaded: dict[str, ToolDefinition]

    def invoke(
        self,
        db: Database,
        call: ToolCall,
        context: Context,
        local: Callable[[ToolCall], Outcome] | None = None,
    ) -> Outcome: ...


class ScopedCatalog[Database, Context, Outcome]:
    """Apply strict policy before native replay or dispatch; serialize local memory effects."""

    def __init__(
        self,
        catalog: _Catalog[Database, Context, Outcome],
        guard: DispatchGuard,
        verify: Callable[[Database, ToolCall, Context, DispatchGuard], str | None],
        denied: Callable[[ToolCall, str], Outcome],
    ) -> None:
        """Retain the native catalog and hide delegation from the parallel planner."""
        self._inner, self._guard = catalog, guard
        self._verify, self._denied = verify, denied
        self.conversation = catalog.conversation
        # The separate delegation scheduler reads these schemas before starting child futures.
        self.core = [tool for tool in catalog.core if tool.name != "delegate_agent"]
        self.loaded = {
            name: tool for name, tool in catalog.loaded.items() if name != "delegate_agent"
        }

    def invoke(
        self,
        db: Database,
        call: ToolCall,
        context: Context,
        local: Callable[[ToolCall], Outcome] | None = None,
    ) -> Outcome:
        """Admit workers and direct graph replay through the same two independent checks."""
        with self._guard.effect_lock() if call.name == "write_memory" else nullcontext():
            if reason := self._guard.denial(call) or self._verify(db, call, context, self._guard):
                return self._denied(call, reason)
            # Workspace/manifest verification may outlast the policy that admitted it.
            if reason := self._guard.denial(call):
                return self._denied(call, reason)
            return self._inner.invoke(db, call, context, local)
