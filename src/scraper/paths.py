"""Project root resolution, so nothing depends on the current working directory."""
import os
from pathlib import Path


def _find_root() -> Path:
    env = os.environ.get("SCRAPER_HOME")
    if env:
        return Path(env).expanduser().resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file() and (parent / "config.toml").is_file():
            return parent
    return Path.cwd()


PROJECT_ROOT = _find_root()


def resolve_path(value) -> str:
    """Anchor a relative config path to PROJECT_ROOT; absolute paths pass through."""
    p = Path(value).expanduser()
    return str(p if p.is_absolute() else PROJECT_ROOT / p)


def stored_path(value) -> str:
    """Form in which a file path is stored in a DB: relative to PROJECT_ROOT when inside it
    (portable, matches existing rows), otherwise absolute. Read it back with resolve_path()."""
    p = Path(os.path.abspath(Path(value).expanduser()))
    try:
        return p.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(p)
