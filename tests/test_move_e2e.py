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
