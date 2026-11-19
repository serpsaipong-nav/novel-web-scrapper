"""End-to-end: a manager's move_to_obsidian against a temp DB/staging/vault (nothing real is touched)."""
from conftest import load_source


def _setup(tmp_path):
    mod = load_source("snowflake")
    stage = tmp_path / "stage"
    vault = tmp_path / "vault"
    stage.mkdir()
    vault.mkdir()
    (tmp_path / "config.local.toml").write_text(
        f'[snowflake]\ndatabase = "{tmp_path / "t.db"}"\nstaging_dir = "{stage}"\nobsidian_vault = "{vault}"\n')
    mgr = mod.SnowflakeManager(mod.Config(config_dir=tmp_path))
    note = stage / "Post One.md"
    note.write_text("fresh download")
    with mgr.db:
        mgr.db.add_post("post-one", "https://example.com/post-one")
        mgr.db.conn.execute(
            "UPDATE snowflake_posts SET status='downloaded', file_path=? WHERE slug='post-one'", [str(note)])
    return mgr, vault


def _in_obsidian(mgr):
    with mgr.db:
        return mgr.db.conn.execute("SELECT in_obsidian FROM snowflake_posts WHERE slug='post-one'").fetchone()[0]


def test_move_copies_new_file_and_marks_moved(tmp_path, capsys):
    mgr, vault = _setup(tmp_path)
    mgr.move_to_obsidian()
    assert (vault / "Snowflake" / "Post One.md").read_text() == "fresh download"
    assert _in_obsidian(mgr) is True
    assert "Moved 1 posts" in capsys.readouterr().out


def test_move_never_overwrites_user_edited_vault_file(tmp_path, capsys):
    mgr, vault = _setup(tmp_path)
    existing = vault / "Snowflake" / "Post One.md"
    existing.parent.mkdir()
    existing.write_text("my edit with [[wikilink]]")
    mgr.move_to_obsidian()
    assert existing.read_text() == "my edit with [[wikilink]]"
    assert (vault / "Snowflake" / "Post One (new).md").read_text() == "fresh download"
    assert _in_obsidian(mgr) is True
    assert "1 existing vault file(s) kept" in capsys.readouterr().out


def test_docs_move_preserves_directory_structure_for_legacy_relative_rows(tmp_path, monkeypatch):
    """Regression: DB rows store project-relative paths ('docs_obsidian/...'); with staging_dir resolved
    to an absolute path, nested doc paths must still be kept (not flattened) and existing files kept."""
    import scraper.paths as paths
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)          # resolve_path anchors here, not the cwd
    mod = load_source("docs")
    note = tmp_path / "stage" / "Snowflake" / "user-guide" / "intro.md"
    note.parent.mkdir(parents=True)
    note.write_text("fresh")
    vault = tmp_path / "vault"
    vault.mkdir()
    (tmp_path / "config.local.toml").write_text(
        f'[docs]\ndatabase = "d.db"\nstaging_dir = "stage"\nobsidian_vault = "{vault}"\n')
    mgr = mod.DocsManager(mod.Config(config_dir=tmp_path))
    with mgr.db:
        mgr.db.add_page("snowflake", "user-guide/intro", "https://example.com/intro", title="Intro")
        mgr.db.conn.execute("UPDATE doc_pages SET status='downloaded', file_path=? WHERE slug='user-guide/intro'",
                            ["stage/Snowflake/user-guide/intro.md"])           # legacy relative form
    edited = vault / "Snowflake" / "user-guide" / "intro.md"
    edited.parent.mkdir(parents=True)
    edited.write_text("my edit")

    mgr.move_to_obsidian()

    assert edited.read_text() == "my edit"
    assert (vault / "Snowflake" / "user-guide" / "intro (new).md").read_text() == "fresh"
    assert not (vault / "Snowflake" / "intro.md").exists()      # not flattened


def test_save_then_move_roundtrip_uses_project_relative_stored_path(tmp_path, monkeypatch):
    """Writer (_save_post) and reader (move) agree: the DB stores a project-relative path under data/staging."""
    import scraper.paths as paths
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    mod = load_source("snowflake")
    vault = tmp_path / "vault"
    vault.mkdir()
    (tmp_path / "config.local.toml").write_text(f'[snowflake]\nobsidian_vault = "{vault}"\n')   # default paths
    mgr = mod.SnowflakeManager(mod.Config(config_dir=tmp_path))

    stored = mgr._save_post("rt", "https://example.com/rt",
                            {"title": "Round Trip", "authors": [], "content": "body", "date": "", "description": ""})
    assert stored == "data/staging/snowflake/Snowflake/Round Trip.md"
    assert (tmp_path / stored).exists()

    with mgr.db:
        mgr.db.add_post("rt", "https://example.com/rt")
        mgr.db.conn.execute("UPDATE snowflake_posts SET status='downloaded', file_path=? WHERE slug='rt'", [stored])
    mgr.move_to_obsidian()
    assert "body" in (vault / "Snowflake" / "Round Trip.md").read_text()
    assert (tmp_path / "data" / "db" / "snowflake.db").exists()
