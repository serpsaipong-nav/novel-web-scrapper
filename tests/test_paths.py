from scraper.paths import PROJECT_ROOT, resolve_path, stored_path


def test_stored_path_is_project_relative_when_inside():
    assert stored_path(PROJECT_ROOT / "data" / "staging" / "blogs" / "a.md") == "data/staging/blogs/a.md"


def test_stored_path_keeps_outside_paths_absolute():
    assert stored_path("/elsewhere/x.md") == "/elsewhere/x.md"


def test_roundtrip_and_legacy_relative_rows_resolve_against_root():
    assert resolve_path(stored_path(PROJECT_ROOT / "a" / "b.md")) == str(PROJECT_ROOT / "a" / "b.md")
    assert resolve_path("blogs_obsidian/Databricks/x.md") == str(PROJECT_ROOT / "blogs_obsidian/Databricks/x.md")
    assert resolve_path("/abs/x.md") == "/abs/x.md"
