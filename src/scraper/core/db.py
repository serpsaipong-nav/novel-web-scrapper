"""DuckDB connection helper shared by all sources."""
from pathlib import Path

import duckdb


def connect(path):
    """Open (creating if needed) a DuckDB file, creating its parent directory first.

    data/db/ is gitignored except novels.db, so it does not exist on a fresh clone.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path))
