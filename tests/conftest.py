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
