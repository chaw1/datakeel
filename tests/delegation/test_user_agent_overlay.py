# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""User specialists share bundled policy while remaining fresh across home and file changes."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from datakeel.agent.providers import FakeProvider
from datakeel.agent.service import create_conversation, send_message
from datakeel.core.agent_models import ConversationCreate, MessageInput, ScriptedResponse
from datakeel.core.errors import ValidationError
from datakeel.delegation.loader import delegate_tool_description, get_agent, list_agents
from datakeel.delegation.tree import call_tree
from datakeel.storage import conversation_store
from tests.delegation.test_execution import request, search

if TYPE_CHECKING:
    from pathlib import Path

    from datakeel.storage.database import Database


@pytest.fixture
def agents_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Install overlays in a newly selected personal home for each test."""
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "user-home"))
    directory = tmp_path / "user-home" / "agents"
    directory.mkdir(parents=True)
    return directory


def write_agent(directory: Path, name: str, extra: str = "") -> Path:
    """Write a small independent user specialist without bundled source mutation."""
    path = directory / f"{name}.yaml"
    path.write_text(f"name: {name}\ndescription: User specialist\ntools: [list_datasets]\n{extra}")
    return path


def test_user_specialists_add_override_and_sort_by_name(agents_dir: Path) -> None:
    """An overlay replaces only the matching identity and advertises new specialist names."""
    write_agent(agents_dir, "catalog-analyst", "max_turns: 2\n")
    write_agent(agents_dir, "aaa-user")
    agents = list_agents()
    assert len(agents) == 7
    assert [item.name for item in agents] == sorted(item.name for item in agents)
    assert get_agent("catalog-analyst").description == "User specialist"
    assert get_agent("catalog-analyst").max_turns == 2
    assert "aaa-user" in delegate_tool_description()


@pytest.mark.parametrize(
    ("extra", "field"),
    [
        ("tools: [invented]\n", "tools.0"),
        ("tools: [delete_files]\n", "tools.0"),
        ("max_turns: 5\n", "max_turns"),
        ("capabilities: [write]\n", "capabilities"),
        ("instructions: " + "x" * 4001, "instructions"),
    ],
)
def test_user_specialist_invalid_contract_is_located(
    agents_dir: Path, extra: str, field: str
) -> None:
    """Overlays cannot bypass tool safety, the turn bound or extra-forbid schemas."""
    path = write_agent(agents_dir, "unsafe")
    text = path.read_text()
    if extra.startswith("tools:"):
        text = text.replace("tools: [list_datasets]\n", "")
    path.write_text(text + extra)
    with pytest.raises(ValidationError, match=f"unsafe.yaml:{field}"):
        list_agents()


@pytest.mark.parametrize("outside", [False, True])
def test_user_specialist_symlinks_are_rejected(
    agents_dir: Path, tmp_path: Path, *, outside: bool
) -> None:
    """Reject symlinks even when their target is inside the allowed directory."""
    target = write_agent(tmp_path if outside else agents_dir, "target")
    (agents_dir / "linked.yaml").symlink_to(target)
    with pytest.raises(ValidationError, match=r"linked\.yaml:document:.*symlink"):
        list_agents()


def test_overlay_directory_symlink_is_rejected(agents_dir: Path, tmp_path: Path) -> None:
    """A redirected agents directory must fail before discovering its files."""
    agents_dir.rmdir()
    agents_dir.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValidationError, match="symlink"):
        list_agents()


def test_overlay_changes_and_home_switch_are_immediate(
    agents_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Editing, deleting and switching homes cannot reuse a cached user registry."""
    path = write_agent(agents_dir, "fresh")
    assert get_agent("fresh").max_turns == 4
    path.write_text(path.read_text() + "max_turns: 1\n")
    assert get_agent("fresh").max_turns == 1
    path.unlink()
    assert "fresh" not in {item.name for item in list_agents()}
    monkeypatch.setenv("DATAKEEL_HOME", str(tmp_path / "other-home"))
    assert len(list_agents()) == 6


@pytest.mark.parametrize("instructions", [None, "Return the exact dataset count first."])
def test_custom_instructions_reach_the_child_system_prompt(
    db: Database, agents_dir: Path, instructions: str | None
) -> None:
    """Real child graph execution receives custom instructions without changing default prompts."""
    extra = "" if instructions is None else f"instructions: {instructions}\n"
    write_agent(agents_dir, "user-reader", extra)
    root = create_conversation(db, ConversationCreate())
    provider = FakeProvider(
        [
            search(),
            request(name="user-reader"),
            ScriptedResponse(agent="user-reader", content="Child result"),
            ScriptedResponse(agent="main", content="Parent result"),
        ]
    )
    list(send_message(db, root.id, MessageInput(content="Delegate a read."), provider=provider))
    child = conversation_store.get(db, call_tree(db, root.id).nodes[1].id)
    prompt = next(message.content for message in child.messages if message.role == "system")
    assert prompt == "User specialist" + (f"\n\n{instructions}" if instructions else "")
    assert ("instructions" in get_agent("user-reader").model_dump()) == (instructions is not None)
