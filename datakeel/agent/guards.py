# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Compatibility re-exports for bounded-progress tool loop guards."""

from datakeel.ontology.loop_guard import PING_WINDOW, REPEAT_LIMIT, GuardSnapshot, LoopGuard

__all__ = ["PING_WINDOW", "REPEAT_LIMIT", "GuardSnapshot", "LoopGuard"]
