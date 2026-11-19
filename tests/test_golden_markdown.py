"""Characterization tests: every source's HTML->markdown output must match the snapshot
captured before the restructure (tests/golden/<source>.md from tests/golden/sample.html)."""
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from conftest import load_source

GOLDEN = Path(__file__).parent / "golden"
HTML = (GOLDEN / "sample.html").read_text()


def _docs_stub():
    base = load_source("docs").BaseSiteScraper

    class Stub(base):
        def discover_pages(self):
            return []

        def fetch_page_content(self, url, slug, retries=3):
            return {}

    return Stub()


def _build(name):
    if name == "docs":
        return _docs_stub(), HTML
    mod = load_source(name)
    if name == "blogs":
        return mod.DatabricksBlogScraper(), HTML
    if name == "medium":
        return mod.MediumScraper(), HTML
    if name == "raindrop":
        return mod.RaindropScraper("token"), HTML
    if name == "snowflake":
        return mod.SnowflakeScraper(), BeautifulSoup(f"<div>{HTML}</div>", "lxml").div
    raise KeyError(name)


@pytest.mark.parametrize("name", ["blogs", "medium", "raindrop", "docs", "snowflake"])
def test_markdown_matches_golden(name):
    scraper, arg = _build(name)
    assert scraper._html_to_markdown(arg) + "\n" == (GOLDEN / f"{name}.md").read_text()
