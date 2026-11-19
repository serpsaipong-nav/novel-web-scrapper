"""Test helpers: load a source module from the new package, or the legacy script during migration."""
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def load_source(name):
    try:
        return importlib.import_module(f"scraper.sources.{name}")
    except ModuleNotFoundError:
        return importlib.import_module(f"scrape_{name}")


SOURCES = ["blogs", "medium", "raindrop", "docs", "snowflake"]


def build_converter(name, html):
    """Return (scraper, arg) so scraper._html_to_markdown(arg) converts html. Snowflake takes an element."""
    from bs4 import BeautifulSoup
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


