"""Helpers for writing scraped notes into an Obsidian vault without clobbering the user's edits."""
import re
import shutil
from pathlib import Path

COPIED = 'copied'              # destination did not exist; file copied
UNCHANGED = 'unchanged'        # destination (or its '(new)' copy) already has identical content
KEPT_EXISTING = 'kept_existing'  # destination differs; it was left alone, new copy saved as '<name> (new)'

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')


def safe_filename(text):
    """Strip characters that are invalid in filenames on Windows/macOS/Linux."""
    return _INVALID_FILENAME_CHARS.sub('', text)


def _same_content(a: Path, b: Path) -> bool:
    return a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()


def copy_into_vault(src, dst):
    """Copy src to dst without ever overwriting an existing vault file.

    If dst exists with different content (the user may have edited it, e.g. added wikilinks),
    it is left untouched and the new download is saved as '<stem> (new)<suffix>'
    ('(new 2)', ... if a different '(new)' copy already exists). Re-running is idempotent.
    Returns COPIED, UNCHANGED or KEPT_EXISTING.
    """
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(src, dst)
        return COPIED
    if _same_content(src, dst):
        return UNCHANGED

    n = 1
    while True:
        tag = '(new)' if n == 1 else f'(new {n})'
        alt = dst.with_name(f'{dst.stem} {tag}{dst.suffix}')
        if not alt.exists():
            shutil.copy2(src, alt)
            return KEPT_EXISTING
        if _same_content(src, alt):
            return KEPT_EXISTING
        n += 1


def require_vault(vault, config_hint):
    """Validate the configured vault path. Prints the same errors the scrapers always did.

    config_hint is the command to show, e.g. 'scraper blogs config set obsidian_vault /path/to/vault'.
    Returns the expanded Path, or None if unusable.
    """
    if not vault:
        print("Error: Obsidian vault path not configured")
        print(f"Run: {config_hint}")
        return None
    path = Path(vault).expanduser()
    if not path.exists():
        print(f"Error: Obsidian vault path does not exist: {path}")
        return None
    return path


def kept_note(kept):
    """Suffix for the 'Moved N ...' summary line when vault files were preserved."""
    if not kept:
        return ''
    return f" ({kept} existing vault file(s) kept; new version saved as '<name> (new)')"
