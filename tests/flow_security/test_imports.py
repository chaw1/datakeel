# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Keep new external packages and unlayered application modules out of the policy domain."""

import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

import datakeel.flow_security


def test_domain_imports_only_core_and_standard_library() -> None:
    """Check type-only imports too, including packages outside the application layers contract."""
    package = Path(datakeel.flow_security.__file__).parent
    violations: list[str] = []
    for path in package.rglob("*.py"):
        parent = ".".join(("datakeel.flow_security", *path.parent.relative_to(package).parts))
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                module = resolve_name("." * node.level + (node.module or ""), parent)
                names = [f"{module}.{item.name}" for item in node.names]
            else:
                continue
            for name in names:
                if name.split(".", 1)[0] in sys.stdlib_module_names or (name + ".").startswith(
                    ("datakeel.core.", "datakeel.flow_security.")
                ):
                    continue
                violations.append(f"{path.name}:{node.lineno} {name}")
    assert not violations
