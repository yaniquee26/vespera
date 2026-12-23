"""Layer rules that keep Studio a thin layer over the services (design: 2026-12-04-studio-app)."""

import ast
from pathlib import Path

import vespera.ui

# Running a test and judging it belong to the engine; Studio reaches them only through
# vespera.services (and the shared report, compare and gate renderers the CLI uses too).
ENGINE_ONLY = {
    "vespera.runner",
    "vespera.agent_runner",
    "vespera.stats",
    "vespera.findings",
    "vespera.snapshot",
    "vespera.cli",
    "vespera.cli_output",
    "vespera.cli_setup",
}


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def test_studio_does_not_run_or_judge_on_its_own() -> None:
    folder = Path(vespera.ui.__file__).parent
    modules = sorted(folder.rglob("*.py"))
    assert modules
    found = {
        path.name: sorted(_imports(path) & ENGINE_ONLY)
        for path in modules
        if _imports(path) & ENGINE_ONLY
    }
    assert found == {}
