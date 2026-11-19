"""A failed fetch must never be reported as "no new chapters" (it hid 15 failing novels for a while)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT, load_source

novels = load_source("novels")


def _manager(tmp_path):
    (tmp_path / "config.local.toml").write_text(
        f'[paths]\ndatabase = "{tmp_path / "n.db"}"\nstaging_dir = "{tmp_path / "stage"}"\n')
    return novels.NovelManager(novels.Config(config_dir=tmp_path))


class _FakeScraper:
    def __init__(self, chapters):
        self._chapters = chapters

    def get_chapter_list(self, slug):
        return self._chapters


def test_single_novel_outcomes(tmp_path, monkeypatch):
    mgr = _manager(tmp_path)
    manager_mod = sys.modules["scraper.sources.novels.manager"]
    novel = {"id": 1, "name": "N", "slug": "n", "url": "https://x/n"}

    monkeypatch.setattr(manager_mod, "get_scraper_for_url", lambda url, cfg: (None, None))
    assert mgr._sync_single_novel(novel) == "skipped"            # no usable URL: not a failure

    monkeypatch.setattr(manager_mod, "get_scraper_for_url", lambda url, cfg: (_FakeScraper([]), "x"))
    assert mgr._sync_single_novel(novel) == "fetch_failed"       # site blocked / 503 / empty list


def test_paused_site_is_skipped_without_requests_and_not_counted_as_failure(tmp_path, monkeypatch, capsys):
    (tmp_path / "config.toml").write_text('[scraper]\npaused_sites = ["blocked.test"]\n')
    mgr = _manager(tmp_path)
    manager_mod = sys.modules["scraper.sources.novels.manager"]

    def must_not_be_called(url, cfg):
        raise AssertionError("a paused novel must not even build a scraper")
    monkeypatch.setattr(manager_mod, "get_scraper_for_url", must_not_be_called)

    assert mgr._sync_single_novel({"id": 1, "name": "P", "slug": "p", "url": "https://www.blocked.test/novel/p"}) == "paused"
    assert mgr.config.is_paused("https://www.Blocked.test/x") and mgr.config.is_paused("https://sub.blocked.test/x")
    assert not mgr.config.is_paused("https://notblocked.test/x") and not mgr.config.is_paused(None)

    summary = mgr._print_sync_summary([("P", "paused"), ("Q", "no_new")])
    assert summary["attempted"] == 1 and summary["failed"] == 0 and summary["paused"] == 1
    assert "paused=1" in capsys.readouterr().out


def test_sync_all_counts_failures_and_prints_summary(tmp_path, monkeypatch, capsys):
    mgr = _manager(tmp_path)
    with mgr.db:
        for i, name in enumerate(["A", "B", "C", "D"]):
            mgr.db.add_novel(name, f"s{i}", f"https://site{i}.test/{i}", f"site{i}.test")
    outcomes = {"A": "no_new", "B": "fetch_failed", "C": "skipped", "D": "error"}
    monkeypatch.setattr(mgr, "_sync_single_novel", lambda novel, parallel=True: outcomes[novel["name"]])

    result = mgr.sync_novel(all_novels=True)

    out = capsys.readouterr().out
    assert "SYNC_SUMMARY attempted=3 synced=0 no_new=1 failed=2 skipped=1" in out
    assert "SYNC_FAILED B (chapter list could not be fetched); D (unexpected error)" in out
    assert result["failed"] == 2 and result["attempted"] == 3


def test_exception_in_one_novel_is_reported_not_swallowed(tmp_path, monkeypatch, capsys):
    mgr = _manager(tmp_path)
    with mgr.db:
        mgr.db.add_novel("A", "a", "https://site.test/a", "site.test")

    def boom(novel, parallel=True):
        raise RuntimeError("kaput")
    monkeypatch.setattr(mgr, "_sync_single_novel", boom)
    mgr.sync_novel(all_novels=True)
    out = capsys.readouterr().out
    assert "failed=1" in out and "A (unexpected error)" in out


# ---- scripts/sync_all.sh status logic, with a fake `uv` so nothing touches the network or real data ----

FAKE_UV = """#!/bin/bash
case "$*" in
  "run python"*) shift 2; exec "$REAL_PYTHON" "$@" ;;
  "run scraper novels sync --all") cat "$FAKE_SYNC_OUT"; exit 0 ;;
  "run scraper novels move --all") echo "FAKE-MOVE-RAN"; exit 0 ;;
esac
echo "unexpected uv call: $*" >&2; exit 99
"""

SCENARIOS = {
    "no_new": ("SYNC_SUMMARY attempted=3 synced=0 no_new=3 failed=0 skipped=1\n", "Novels: no_new", False),
    "synced": ("Found 5 new chapters (1 to 5)\nSYNC_SUMMARY attempted=3 synced=1 no_new=2 failed=0 skipped=0\n",
               "Novels: synced", True),
    "partial": ("Found 1 new chapters (9 to 9)\nSYNC_SUMMARY attempted=3 synced=1 no_new=0 failed=2 skipped=0\n"
                "SYNC_FAILED B (chapter list could not be fetched)\n", "Novels: partial (2 of 3 novels failed)", True),
    "all_failed": ("SYNC_SUMMARY attempted=3 synced=0 no_new=0 failed=3 skipped=0\n",
                   "Novels: failed (3 of 3 novels failed)", False),
    "paused": ("SYNC_SUMMARY attempted=1 synced=0 no_new=1 failed=0 skipped=1 paused=15\n",
               "Novels: no_new (15 paused)", False),
    "paused_and_failed": ("SYNC_SUMMARY attempted=4 synced=0 no_new=2 failed=2 skipped=0 paused=6\n",
                          "Novels: partial (2 of 4 novels failed, 6 paused)", False),
    "no_summary": ("something unexpected\n", "Novels: failed (no sync summary in output)", False),
}


@pytest.mark.parametrize("name", SCENARIOS)
def test_sync_all_reports_real_status(name, tmp_path):
    sync_out, expected, moved = SCENARIOS[name]
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "sync_all.sh", tmp_path / "scripts" / "sync_all.sh")
    (tmp_path / "config.toml").write_text(
        "[sync]\nnovels = true\nblogs = false\nmedium = false\nraindrop = false\nsnowflake = false\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "uv").write_text(FAKE_UV)
    (fake / "uv").chmod(0o755)
    (tmp_path / "sync_out.txt").write_text(sync_out)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "REAL_PYTHON": sys.executable,
           "FAKE_SYNC_OUT": str(tmp_path / "sync_out.txt")}
    subprocess.run(["bash", str(tmp_path / "scripts" / "sync_all.sh")], env=env, cwd="/", check=True,
                   capture_output=True, timeout=60)
    log = (tmp_path / "data" / "logs" / "sync.log").read_text()
    assert expected in log
    assert ("FAKE-MOVE-RAN" in log) == moved                      # move still runs when anything new arrived
