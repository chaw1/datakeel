# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Statement traversal preserves every size limit and detects deeply nested definitions."""

import ast
from pathlib import Path

import pytest

from scripts import check_size


def test_statement_traversal_matches_full_ast_for_nested_control_flow() -> None:
    """Classes, async bodies, handlers and match cases cannot hide oversized helpers."""
    source = """
@decorator(lambda: [value for value in range(100)])
def outer(value: list[int] = [1]):
    class Inner:
        async def method(self):
            async with context():
                async for item in stream():
                    def nested(): pass
    try:
        if value:
            def conditional(): pass
    except ValueError:
        def handler(): pass
    finally:
        def cleanup(): pass
    match value:
        case [head, *tail] if head:
            def matched(): pass
    return lambda: value
"""
    tree = ast.parse(source)
    expected = {
        (node.name, node.lineno, node.end_lineno)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    actual = {
        (node.name, node.lineno, node.end_lineno)
        for node in check_size._functions(tree)  # noqa: SLF001  # Gate equivalence boundary.
    }
    assert actual == expected
    assert len(actual) == 7


@pytest.mark.parametrize("wrapper", ["", "class Outer:\n", "try:\n"])
def test_oversized_nested_helper_still_fails_the_real_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, wrapper: str
) -> None:
    """Negative controls use the unchanged sixty-line limit through the public entry point."""
    monkeypatch.chdir(tmp_path)
    path = Path("scripts/large.py")
    path.parent.mkdir()
    body = "def too_large():\n" + "    pass\n" * check_size.FUNCTION_LIMIT
    if wrapper:
        body = wrapper + "".join("    " + line for line in body.splitlines(keepends=True))
        if wrapper.startswith("try"):
            body += "except ValueError:\n    pass\n"
    path.write_text(body)
    assert any("too_large has 61 lines" in problem for problem in check_size.violations())


@pytest.mark.parametrize(("root", "limit"), [("scripts", 400), ("tests", 600)])
def test_file_size_limits_remain_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, root: str, limit: int
) -> None:
    """Oversized files still fail independently of the optimized function walker."""
    monkeypatch.chdir(tmp_path)
    path = Path(root) / "large.py"
    path.parent.mkdir()
    path.write_text("pass\n" * (limit + 1))
    assert check_size.violations() == [f"{path}: file exceeds {limit} lines"]
