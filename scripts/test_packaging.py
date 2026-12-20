#!/usr/bin/env python3
"""The uvx package (pyproject.toml) must ship every local module the server
imports and every data file it reads, or `uvx ... kb-mcp` breaks at runtime
while the repo's own tests stay green."""

import ast
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def _force_include() -> dict[str, str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]


def _local_imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
        elif isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
    return {n for n in names if (SCRIPTS / f"{n}.py").exists()}


def test_entry_point_module_is_shipped():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    target = data["project"]["scripts"]["kb-mcp"]          # kb_mcp.kb_cli:main
    module = target.split(":")[0].replace(".", "/") + ".py"
    assert module in _force_include().values()


def test_every_local_import_is_shipped():
    shipped = {Path(dst).stem for src, dst in _force_include().items() if src.endswith(".py")}
    todo, seen = ["kb_cli"], set()
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        todo.extend(_local_imports(SCRIPTS / f"{mod}.py"))
    missing = seen - shipped
    assert not missing, f"add to [tool.hatch.build.targets.wheel.force-include]: {missing}"


def test_data_files_the_server_reads_are_shipped():
    src = (SCRIPTS / "mcp_server.py").read_text(encoding="utf-8")
    read = set(re.findall(r'DATA_DIR / "([\w.]+\.json)"', src))
    refreshed = set(re.search(r"_REMOTE_DATA_FILES = \(([^)]*)\)", src).group(1)
                    .replace('"', "").replace(" ", "").split(","))
    shipped = {Path(dst).name for dst in _force_include().values() if "/data/" in dst}
    # Embedding modes only; not bundled (the package has no fastembed).
    optional = {"concept_embeddings.json", "resource_embeddings.json"}
    assert (read - optional) <= shipped
    assert refreshed <= shipped


def test_mcp_pin_matches_requirements():
    """Dependabot bumps requirements-mcp.txt; the package must not lag."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    reqs = [l.strip() for l in (SCRIPTS / "requirements-mcp.txt").read_text().splitlines()
            if l.strip() and not l.startswith("#")]
    assert sorted(data["project"]["dependencies"]) == sorted(reqs)
