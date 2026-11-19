"""Characterization of per-source Config: property values (defaults, base overrides, local overrides)
and the exact bytes `config set` writes. Runs only against temp dirs, never the real config files.
Snapshot: tests/golden/config_snapshot.json (regenerate deliberately with UPDATE_GOLDEN=1)."""
import json
import os
from pathlib import Path

import pytest

from conftest import ROOT, load_source

SNAP = Path(__file__).parent / "golden" / "config_snapshot.json"
SOURCES = ["novels", "blogs", "medium", "raindrop", "snowflake", "docs"]

# (key, value) pairs written through Config.set; novels needs a leading section.
SETS = {
    "novels": [("paths", "obsidian_vault", "/v/n"), ("scraper", "max_workers", 6), ("scraper", "delay", 2.5)],
    "blogs": [("obsidian_vault", "/v/b"), ("max_workers", 9), ("delay", 2.5)],
    "medium": [("obsidian_vault", "/v/m"), ("users", ["alice", "bob"]), ("sid", "SID")],
    "raindrop": [("obsidian_vault", "/v/r"), ("test_token", "TOK"), ("route_medium", False)],
    "snowflake": [("obsidian_vault", "/v/s"), ("max_workers", 3)],
    "docs": [("obsidian_vault", "/v/d"), ("aws_paths", ["AmazonS3/latest/userguide"]), ("max_retries", 5)],
}


def _props(cfg):
    out = {}
    for name in sorted(dir(type(cfg))):
        if isinstance(getattr(type(cfg), name), property):
            v = getattr(cfg, name)
            out[name] = v.replace(str(ROOT), "<ROOT>") if isinstance(v, str) else v
    return out


def _snapshot(source, tmp_path):
    Config = load_source(source).Config
    result = {"defaults": _props(Config(config_dir=tmp_path))}
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.toml").write_text(
        "[paths]\ndelay = 7\n[scraper]\ndelay = 7.5\nmax_workers = 2\n"
        f"[{source}]\ndelay = 7.5\nmax_workers = 2\nstaging_dir = \"stg\"\n")
    result["base_override"] = _props(Config(config_dir=base))
    cfg = Config(config_dir=tmp_path)
    for item in SETS[source]:
        cfg.set(*item)
    result["after_set"] = _props(cfg)
    result["local_file"] = (tmp_path / "config.local.toml").read_text()
    result["reloaded"] = _props(Config(config_dir=tmp_path))
    return result


@pytest.mark.parametrize("source", SOURCES)
def test_config_matches_snapshot(source, tmp_path):
    got = _snapshot(source, tmp_path)
    snaps = json.loads(SNAP.read_text()) if SNAP.exists() else {}
    if os.environ.get("UPDATE_GOLDEN"):
        snaps[source] = got
        SNAP.write_text(json.dumps(snaps, indent=2, sort_keys=True) + "\n")
    assert got == snaps[source]
