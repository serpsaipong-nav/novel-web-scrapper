"""copy_into_vault must never overwrite an existing vault file (the user edits clippings)."""
from scraper.core.obsidian import COPIED, KEPT_EXISTING, UNCHANGED, copy_into_vault, safe_filename


def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def test_copies_when_missing(tmp_path):
    src = _w(tmp_path / "stage/a.md", "v1")
    dst = tmp_path / "vault/Sub/a.md"
    assert copy_into_vault(src, dst) == COPIED
    assert dst.read_text() == "v1"


def test_identical_existing_is_noop(tmp_path):
    src = _w(tmp_path / "stage/a.md", "same")
    dst = _w(tmp_path / "vault/a.md", "same")
    assert copy_into_vault(src, dst) == UNCHANGED
    assert sorted(p.name for p in dst.parent.iterdir()) == ["a.md"]


def test_edited_existing_is_preserved_and_new_copy_saved(tmp_path):
    src = _w(tmp_path / "stage/a.md", "fresh download")
    dst = _w(tmp_path / "vault/a.md", "user edit with [[wikilink]]")
    assert copy_into_vault(src, dst) == KEPT_EXISTING
    assert dst.read_text() == "user edit with [[wikilink]]"
    assert (dst.parent / "a (new).md").read_text() == "fresh download"


def test_rerun_is_idempotent_and_newer_versions_get_numbered(tmp_path):
    src = _w(tmp_path / "stage/a.md", "v2")
    dst = _w(tmp_path / "vault/a.md", "edited")
    copy_into_vault(src, dst)
    copy_into_vault(src, dst)          # same content again: no extra file
    assert sorted(p.name for p in dst.parent.iterdir()) == ["a (new).md", "a.md"]
    src.write_text("v3")               # re-download changed upstream
    copy_into_vault(src, dst)
    assert (dst.parent / "a (new 2).md").read_text() == "v3"
    assert (dst.parent / "a (new).md").read_text() == "v2"
    assert dst.read_text() == "edited"


def test_safe_filename_strips_invalid_chars():
    assert safe_filename('A: B/C\\D|E?F*G<H>I"J') == "A BCDEFGHIJ"
