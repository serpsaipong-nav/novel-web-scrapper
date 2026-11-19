"""Characterization tests: every source's HTML->markdown output must match the snapshot
captured from the pre-restructure code (commit 835b54c5b).

Fixtures: tests/golden/sample.html (synthetic) and tests/golden/real/*.html (real public pages).
Snapshots: <fixture>.<source>.md next to each fixture. Real pages are wrapped in <article>/<div>,
so flat-input converters (blogs/medium/raindrop/snowflake) legitimately emit little for them;
that is existing behaviour and is pinned on purpose.
"""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from conftest import load_source

GOLDEN = Path(__file__).parent / "golden"
SOURCES = ["blogs", "medium", "raindrop", "docs", "snowflake"]
FIXTURES = sorted(GOLDEN.glob("*.html")) + sorted((GOLDEN / "real").glob("*.html"))


def _build(name, html):
    if name == "docs":
        base = load_source("docs").BaseSiteScraper

        class Stub(base):
            def discover_pages(self):
                return []

            def fetch_page_content(self, url, slug, retries=3):
                return {}

        return Stub(), html
    mod = load_source(name)
    if name == "snowflake":
        return mod.SnowflakeScraper(), BeautifulSoup(f"<div>{html}</div>", "lxml").div
    scraper = {"blogs": lambda: mod.DatabricksBlogScraper(),
               "medium": lambda: mod.MediumScraper(),
               "raindrop": lambda: mod.RaindropScraper("token")}[name]()
    return scraper, html


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda p: p.stem)
def test_markdown_matches_golden(fixture, source):
    scraper, arg = _build(source, fixture.read_text())
    expected = fixture.with_name(f"{fixture.stem}.{source}.md").read_text()
    assert scraper._html_to_markdown(arg) + "\n" == expected
