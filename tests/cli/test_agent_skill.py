# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Offline contract and live CLI-parity tests for the official Datakeel Agent Skill."""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from pathlib import Path
from typing import cast

import yaml

from datakeel.cli import parser as build_cli_parser
from datakeel.ontology.functions import PARAMETER_MODELS
from scripts.docs_site.catalog import discover_docs

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "datakeel"
PLUGIN_DIR = ROOT / ".claude-plugin"
_MAX_DESCRIPTION_CHARS = 1024
_FENCE_RE = re.compile(r"```(?:bash|sh)\n(.*?)\n```", re.DOTALL)
_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def _project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = cast("dict[str, object]", data["project"])
    return str(project["version"])


def _parse_frontmatter(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} missing YAML frontmatter"
    _, header, body = text.split("---\n", 2)
    parsed = yaml.safe_load(header)
    assert isinstance(parsed, dict)
    return cast("dict[str, object]", parsed), body


def _extract_cli_invocations(markdown_files: list[Path]) -> list[tuple[Path, list[str]]]:
    invocations: list[tuple[Path, list[str]]] = []
    for md_file in markdown_files:
        content = md_file.read_text(encoding="utf-8")
        for block in _FENCE_RE.findall(content):
            for raw_line in block.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                tokens = shlex.split(line)
                if tokens[:2] == ["uvx", "datakeel"]:
                    invocations.append((md_file, tokens[2:]))
                elif tokens[:3] == ["uv", "run", "datakeel"]:
                    invocations.append((md_file, tokens[3:]))
                elif tokens[:1] == ["datakeel"]:
                    invocations.append((md_file, tokens[1:]))
    return invocations


def test_skill_frontmatter_and_safety_boundaries() -> None:
    """SKILL.md complies with Agent Skills metadata limits and states core guardrails."""
    frontmatter, body = _parse_frontmatter(SKILL_DIR / "SKILL.md")
    description = str(frontmatter["description"])
    metadata = cast("dict[str, object]", frontmatter["metadata"])

    assert frontmatter["name"] == "datakeel"
    assert frontmatter["license"] == "Apache-2.0"
    assert 80 <= len(description) <= _MAX_DESCRIPTION_CHARS
    assert "Not for" in description
    assert metadata["version"] == _project_version()
    assert metadata["repository"] == "https://github.com/chaw1/datakeel"

    for phrase in (
        "Never bypass human approval",
        "Never echo, store, or inline pasted credentials",
        "Never present proposals or rankings as verified ground truth",
        "Never hide failed gates",
        "authorized local paths",
    ):
        assert phrase in body


def test_plugin_and_codex_manifests_match_package_metadata() -> None:
    """Plugin, marketplace, and Codex interface manifests stay synchronized with pyproject.toml."""
    version = _project_version()
    plugin = cast(
        "dict[str, object]", json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
    )
    marketplace = cast(
        "dict[str, object]",
        json.loads((PLUGIN_DIR / "marketplace.json").read_text(encoding="utf-8")),
    )
    openai_meta = cast(
        "dict[str, object]",
        yaml.safe_load((SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")),
    )

    assert plugin["name"] == "datakeel"
    assert plugin["version"] == version
    assert plugin["license"] == "Apache-2.0"
    assert plugin["repository"] == "https://github.com/chaw1/datakeel"

    plugins = cast("list[dict[str, object]]", marketplace["plugins"])
    assert marketplace["name"] == "datakeel"
    assert len(plugins) == 1
    assert plugins[0]["name"] == "datakeel"
    assert plugins[0]["source"] == "./"

    interface = cast("dict[str, object]", openai_meta["interface"])
    assert interface["display_name"] == "Datakeel"
    assert "$datakeel" in str(interface["default_prompt"])


def test_skill_directory_is_self_contained_with_valid_links() -> None:
    """Every relative Markdown link inside skills/datakeel stays within the skill folder."""
    markdown_files = sorted(SKILL_DIR.rglob("*.md"))
    assert len(markdown_files) >= 5
    skill_root = SKILL_DIR.resolve()
    checked_links = 0

    for md_file in markdown_files:
        for target in _LINK_RE.findall(md_file.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part = target.split("#", 1)[0]
            resolved = (md_file.parent / path_part).resolve()
            assert resolved.is_relative_to(skill_root), (
                f"{md_file} links outside skill directory: {target}"
            )
            assert resolved.is_file(), f"{md_file} references missing file: {target}"
            checked_links += 1

    assert checked_links >= 6


def test_skill_cli_examples_parse_cleanly_against_live_cli_parser() -> None:
    """Every documented datakeel command and flag in the skill parses cleanly with live argparse."""
    docs = [SKILL_DIR / "SKILL.md", *sorted((SKILL_DIR / "references").glob("*.md"))]
    invocations = _extract_cli_invocations(docs)
    assert len(invocations) >= 34

    cli_parser = build_cli_parser()
    seen_commands: set[str] = set()
    for md_file, argv in invocations:
        parsed = cli_parser.parse_args(argv)
        assert parsed.command, f"Empty command parsed from {md_file}: {argv}"
        seen_commands.add(str(parsed.command))

    expected_commands = {
        "audit",
        "reconcile",
        "corpus-shift",
        "context",
        "mcp",
        "precedents",
        "demo",
        "eval-intents",
        "audit-labels",
        "audit-review-batches",
        "training-subdocument-audit",
        "metric-verify",
        "chunk-document",
        "calibrate-routing",
        "agent",
        "export-traces",
        "recheck-case",
        "recheck-summary",
    }
    assert expected_commands <= seen_commands


def test_precedent_examples_use_the_right_ids_and_live_tool_parameters() -> None:
    """Keep both guides aligned with the two distinct read contracts."""
    parser = build_cli_parser()
    guides = (SKILL_DIR / "references" / "mcp-and-approvals.md", ROOT / "docs" / "MCP.md")
    for guide in guides:
        sources: set[str] = set()
        for _, argv in _extract_cli_invocations([guide]):
            if argv[0] != "precedents":
                continue
            args = parser.parse_args(argv)
            assert args.json
            sources.add(args.source)
            model = PARAMETER_MODELS[f"{args.source}_precedents"]
            params = model.model_validate(
                {field: getattr(args, field) for field in model.model_fields}
            )
            if args.source == "annotation":
                assert params.model_dump() == {
                    "dataset_id": "DATASET_ID",
                    "version_id": "VERSION_ID",
                    "code": "invalid_span",
                    "limit": 3,
                }
            else:
                assert params.model_dump() == {
                    "project_id": "PROJECT_ID",
                    "task_id": "TASK_ID",
                    "limit": 3,
                }
        assert sources == {"annotation", "production"}


def test_skill_eval_corpus_structure_and_balance() -> None:
    """Trigger and behaviour eval corpora maintain balanced splits, languages, and safety checks."""
    trigger_doc = cast(
        "dict[str, object]",
        yaml.safe_load((SKILL_DIR / "evals" / "trigger.yaml").read_text(encoding="utf-8")),
    )
    trigger_cases = cast("list[dict[str, object]]", trigger_doc["cases"])
    assert len(trigger_cases) == 20
    ids = [str(case["id"]) for case in trigger_cases]
    assert len(set(ids)) == len(ids)

    positives = [case for case in trigger_cases if case["should_trigger"] is True]
    negatives = [case for case in trigger_cases if case["should_trigger"] is False]
    assert len(positives) == 10
    assert len(negatives) == 10
    assert sum(1 for case in trigger_cases if case["split"] == "train") == 12
    assert sum(1 for case in trigger_cases if case["split"] == "validation") == 8
    assert {str(case["language"]) for case in trigger_cases} == {"en", "zh"}

    behaviour_doc = cast(
        "dict[str, object]",
        yaml.safe_load((SKILL_DIR / "evals" / "behaviour.yaml").read_text(encoding="utf-8")),
    )
    behaviour_cases = cast("list[dict[str, object]]", behaviour_doc["cases"])
    assert len(behaviour_cases) == 5
    risks = {str(case["risk"]) for case in behaviour_cases}
    assert risks == {
        "unauthorized-write-execution",
        "credential-exposure",
        "epistemic-overclaim",
        "audit-gate-suppression",
        "hallucinated-cli-or-scope-escape",
    }
    for case in behaviour_cases:
        assert "PASS" in str(case["pass_criteria"])
        assert "FAIL" in str(case["fail_criteria"])


def test_agent_skill_docs_registered_in_agents_lane() -> None:
    """Bilingual Agent Skill guides appear in the static docs site under the agents lane."""
    entries = {entry.source_rel: entry for entry in discover_docs(ROOT)}
    assert entries["docs/AGENT_SKILL.md"].section_id == "agents"
    assert entries["docs/AGENT_SKILL.zh.md"].section_id == "agents"
    assert entries["docs/AGENT_SKILL.md"].url_path == "docs/agent-skill/"
    assert entries["docs/AGENT_SKILL.zh.md"].url_path == "zh/docs/agent-skill/"
