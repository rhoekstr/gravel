"""The docs must match the package: every public name listed, every code sample valid."""

import inspect
import re
from pathlib import Path

import gravel
import pytest
from test_examples_api import _missing_names

ROOT = Path(__file__).resolve().parents[2]
API_PAGE = ROOT / "docs/api/python.md"
PAGES = [ROOT / "README.md", ROOT / "REFERENCE.md", *sorted((ROOT / "docs").glob("*.md"))]

pytestmark = pytest.mark.skipif(not API_PAGE.exists(), reason="docs/ not present")


def test_api_page_lists_every_public_name():
    page = API_PAGE.read_text(encoding="utf-8")
    listed = set(re.findall(r"^\.\. auto(?:class|function):: (\w+)$", page, re.M))
    public = {
        n for n in gravel.__all__
        if inspect.isclass(getattr(gravel, n)) or inspect.isroutine(getattr(gravel, n))
    }
    assert sorted(public - listed) == []


def test_reference_mentions_every_public_name():
    words = set(re.findall(r"\w+", (ROOT / "REFERENCE.md").read_text(encoding="utf-8")))
    assert sorted(set(gravel.__all__) - words) == []


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_python_samples_use_real_names(page):
    text = page.read_text(encoding="utf-8")
    for sample in re.findall(r"```python\n(.*?)```", text, re.S):
        assert _missing_names(sample) == [], sample
