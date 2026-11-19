"""Characterization tests: every source's HTML->markdown output must match the snapshot
captured from the pre-restructure code (commit 835b54c5b).

Fixtures: tests/golden/sample.html (synthetic) and tests/golden/real/*.html (real public pages).
Snapshots: <fixture>.<source>.md next to each fixture. Real pages are wrapped in <article>/<div>,
so flat-input converters (blogs/medium/raindrop/snowflake) legitimately emit little for them;
that is existing behaviour and is pinned on purpose.
"""
from pathlib import Path

import pytest
from conftest import build_converter

GOLDEN = Path(__file__).parent / "golden"
SOURCES = ["blogs", "medium", "raindrop", "docs", "snowflake"]
FIXTURES = sorted(GOLDEN.glob("*.html")) + sorted((GOLDEN / "real").glob("*.html"))


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda p: p.stem)
def test_markdown_matches_golden(fixture, source):
    scraper, arg = build_converter(source, fixture.read_text())
    expected = fixture.with_name(f"{fixture.stem}.{source}.md").read_text()
    assert scraper._html_to_markdown(arg) + "\n" == expected
