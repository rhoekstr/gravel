"""Every ``gravel`` name used in examples/ and scripts/ must exist.

These files are not run in CI (they need OSM extracts or the network), so an API
removal can break them silently, as 3.0.0 did.
"""

import ast
from pathlib import Path

import gravel
import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted([*ROOT.glob("examples/python/*.py"), *ROOT.glob("scripts/*.py")])
# Only present when the matching optional dependency was compiled in.
OPTIONAL = {
    "CapacityConfig", "EdgeMetadata", "OSMConfig", "SpeedProfile", "estimate_capacity",
    "write_betweenness_parquet", "write_county_fragility_parquet", "write_fragility_parquet",
}


def _missing_names(source: str) -> list[str]:
    missing = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            names = [node.attr] if node.value.id == "gravel" else []
        elif isinstance(node, ast.ImportFrom) and node.module == "gravel":
            names = [alias.name for alias in node.names]
        else:
            continue
        missing += [
            f"line {node.lineno}: gravel.{n}"
            for n in names
            if n not in OPTIONAL and not hasattr(gravel, n)
        ]
    return missing


@pytest.mark.skipif(not FILES, reason="examples/ and scripts/ not present")
@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_gravel_names_exist(path):
    assert _missing_names(path.read_text(encoding="utf-8")) == []


def test_checker_catches_removed_api():
    assert _missing_names("import gravel\ngravel.load_osm_graph('x')\n")
    assert _missing_names("from gravel import hazards\n")
