# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Enforce source-size limits independently of style rules."""

import ast
from collections.abc import Iterator
from pathlib import Path

from rich.console import Console

PYTHON_FILE_LIMIT = 400
TEST_FILE_LIMIT = 600
FUNCTION_LIMIT = 60
COMPONENT_LIMIT = 300
AGENT_PACKAGE_LIMIT = 1500
FLOW_SECURITY_PACKAGE_LIMIT = 1500
RUNTIME_PACKAGE_LIMIT = 1500
WORKFLOWS_PACKAGE_LIMIT = 1500
ROUTING_PACKAGE_LIMIT = 1500
DELEGATION_PACKAGE_LIMIT = 1500
MEMORY_PACKAGE_LIMIT = 1500
TRANSCRIPTION_PACKAGE_LIMIT = 1500
KG_PACKAGE_LIMIT = 1500
KG_EVAL_PACKAGE_LIMIT = 1500
EXTRACTION_RUNTIME_PACKAGE_LIMIT = 600


def _functions(tree: ast.AST) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    pending = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node
        # Function definitions are statements. Expressions and match patterns cannot
        # contain them; still descend through classes, handlers and match-case bodies.
        pending.extend(
            child
            for child in ast.iter_child_nodes(node)
            if not isinstance(child, (ast.expr, ast.pattern))
        )


def _python_violations(path: Path, limit: int) -> list[str]:
    source = path.read_text()
    problems = [f"{path}: file exceeds {limit} lines"] if len(source.splitlines()) > limit else []
    for node in _functions(ast.parse(source)):
        length = (node.end_lineno or node.lineno) - node.lineno + 1
        if length > FUNCTION_LIMIT:
            problems.append(f"{path}:{node.lineno}: {node.name} has {length} lines")
    return problems


def violations() -> list[str]:
    """Find oversized hand-written Python and TypeScript components."""
    problems: list[str] = []
    for root in ("datakeel", "tests", "scripts", "examples"):
        for path in Path(root).rglob("*.py"):
            limit = TEST_FILE_LIMIT if root == "tests" else PYTHON_FILE_LIMIT
            problems.extend(_python_violations(path, limit))
    problems.extend(
        f"{path}: component exceeds {COMPONENT_LIMIT} lines"
        for path in Path("web/src").rglob("*.tsx")
        if len(path.read_text().splitlines()) > COMPONENT_LIMIT
    )
    for package, limit in (
        ("agent", AGENT_PACKAGE_LIMIT),
        ("flow_security", FLOW_SECURITY_PACKAGE_LIMIT),
        ("runtime", RUNTIME_PACKAGE_LIMIT),
        ("workflows", WORKFLOWS_PACKAGE_LIMIT),
        ("routing", ROUTING_PACKAGE_LIMIT),
        ("delegation", DELEGATION_PACKAGE_LIMIT),
        ("memory", MEMORY_PACKAGE_LIMIT),
        ("kg", KG_PACKAGE_LIMIT),
        ("transcription", TRANSCRIPTION_PACKAGE_LIMIT),
        ("kg_eval", KG_EVAL_PACKAGE_LIMIT),
        ("extraction_runtime", EXTRACTION_RUNTIME_PACKAGE_LIMIT),
    ):
        lines = sum(
            len(path.read_text().splitlines()) for path in Path(f"datakeel/{package}").rglob("*.py")
        )
        if lines > limit:
            problems.append(f"datakeel/{package}: {lines} lines exceeds {limit}")
    return problems


def main() -> None:
    """Fail a local or CI check when implementation grows beyond its limits."""
    problems = violations()
    Console().print("\n".join(problems) if problems else "Source size limits passed.")
    raise SystemExit(bool(problems))


if __name__ == "__main__":
    main()
