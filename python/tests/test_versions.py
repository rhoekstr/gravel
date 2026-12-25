"""One version number, kept in several files."""

import re
from pathlib import Path

import gravel
import pytest

ROOT = Path(__file__).resolve().parents[2]
PLACES = {
    "pyproject.toml": r'^version = "([\d.]+)"',
    "CMakeLists.txt": r"^project\(Gravel VERSION ([\d.]+)",
    "docs/conf.py": r'^release = "([\d.]+)"',
    "README.md": r"^\s*version = \{([\d.]+)\}",
    "CLAUDE.md": r"current \*\*([\d.]+)\*\*",
}


@pytest.mark.skipif(not (ROOT / "docs/conf.py").exists(), reason="not a source checkout")
@pytest.mark.parametrize("name", PLACES)
def test_versions_agree(name):
    found = re.search(PLACES[name], (ROOT / name).read_text(encoding="utf-8"), re.M)
    assert found and found[1] == gravel.__version__
