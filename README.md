# Web Scraper Suite

Six scrapers that pull content from various sources, track state in DuckDB, and sync files to an Obsidian vault. All commands run via `uv run scraper <source> <command>` (sources: `novels`, `blogs`, `medium`, `raindrop`, `snowflake`, `docs`).

## Scrapers

| Command | Source | Obsidian folder | Tags |
|--------|--------|-----------------|------|
| `scraper novels` | Web novels (3 sites) | Novels vault | `book/novel` |
| `scraper blogs` | Databricks blog + glossary | Clippings vault | `clippings`, `databricks` |
| `scraper medium` | Medium RSS by username | Clippings vault | `clippings`, `medium` |
| `scraper raindrop` | Raindrop.io bookmarks | Clippings vault | `clippings`, `raindrop` |
| `scraper snowflake` | Snowflake blog | Clippings vault | `clippings`, `snowflake` |
| `scraper docs` | Docs sites (Databricks, Claude Code, Snowflake, Soda, AWS) | Docs vault | `clippings`, `documentation` |

---

## Requirements

- Python 3.11+
- [uv](https://github.com/astral-sh/uv) package manager

```bash
uv sync
```

---

## Configuration

All settings live in `config.toml`. Machine-specific overrides (vault paths, API tokens) go in `config.local.toml`, which is gitignored.

### Set vault paths

```bash
uv run scraper novels    config set obsidian_vault "/path/to/vault/Novels"
uv run scraper blogs     config set obsidian_vault "/path/to/vault/Clippings"
uv run scraper medium    config set obsidian_vault "/path/to/vault/Clippings"
uv run scraper raindrop  config set obsidian_vault "/path/to/vault/Clippings"
uv run scraper snowflake config set obsidian_vault "/path/to/vault/Clippings"
uv run scraper docs      config set obsidian_vault "/path/to/vault/Docs"
```

### Set API tokens

```bash
# Raindrop — create test token at https://app.raindrop.io/settings/integrations
uv run scraper raindrop config set test_token "TOKEN"

# Medium (for member-only posts) — copy sid/uid from browser cookies
uv run scraper medium config set sid "SID"
uv run scraper medium config set uid "UID"
```

---

## Controlling which pipelines run

The `[sync]` section in `config.toml` (or `config.local.toml`) controls what `scripts/sync_all.sh` runs:

```toml
[sync]
novels    = true
blogs     = true
medium    = true
raindrop  = true
docs      = true
snowflake = false

# Which doc sites to include (options: snowflake, soda, aws, databricks, claude-code)
doc_sites = ["databricks", "claude-code"]
```

Set any pipeline to `false` to skip it. Add or remove entries from `doc_sites` to control which documentation sources are scraped.

---

## Novels (`scraper novels`)

Supports **freewebnovel.com**, **novelbin.com**, and **lightnovelstranslations.com**.

```bash
# Add a novel
uv run scraper novels add --url "https://freewebnovel.com/my-vampire-system.html" --name "My Vampire System"

# Check for new chapters
uv run scraper novels check

# Download + sync new chapters to Obsidian
uv run scraper novels sync --all
uv run scraper novels move --all

# List tracked novels
uv run scraper novels list

# Import novels already in Obsidian
uv run scraper novels scan-obsidian
```

---

## Databricks Blog (`scraper blogs`)

```bash
uv run scraper blogs discover          # find new posts
uv run scraper blogs scrape --parallel # download
uv run scraper blogs move --all        # copy to Obsidian
uv run scraper blogs status
uv run scraper blogs retry             # reset failed → pending
```

---

## Medium (`scraper medium`)

```bash
uv run scraper medium add-user USERNAME
uv run scraper medium discover
uv run scraper medium scrape --parallel
uv run scraper medium move --all
uv run scraper medium status
```

---

## Raindrop (`scraper raindrop`)

Medium URLs are automatically routed to `data/db/medium.db`. YouTube URLs are saved as transcripts under a `YouTube/` subfolder.

```bash
uv run scraper raindrop discover
uv run scraper raindrop scrape --parallel
uv run scraper raindrop move --all
uv run scraper raindrop status
uv run scraper raindrop fix            # diagnose failures
uv run scraper raindrop retry
```

---

## Snowflake Blog (`scraper snowflake`)

```bash
uv run scraper snowflake discover
uv run scraper snowflake scrape --parallel
uv run scraper snowflake move --all
uv run scraper snowflake status
```

---

## Docs (`scraper docs`)

Supported sites: `snowflake`, `soda`, `aws`, `databricks`, `claude-code`.

> **Warning:** `aws` without specific paths will discover 100k+ pages. Always set `aws_paths` in config first.

```bash
uv run scraper docs discover [--site KEY]
uv run scraper docs scrape --parallel [--site KEY]
uv run scraper docs move --all [--site KEY]
uv run scraper docs status [--site KEY]

# Limit AWS to specific services
uv run scraper docs config set aws_paths '["AmazonS3/latest/userguide"]'
```

---

## Daily Sync (`scripts/sync_all.sh`)

Runs all enabled pipelines in parallel. Novels are skipped if no new chapters are found.

```bash
./scripts/sync_all.sh
```

Output:

```
Scraper Pipeline  2026-05-07 03:00:00

  ✓  Novels       synced              42s
  ✓  Blogs        done                18s
  ✓  Medium       done                12s
  ✓  Raindrop     done                31s
  ✓  Docs         done               180s

Done in 184s — logged to data/logs/sync.log
```

### Logs

| File | Contents |
|------|----------|
| `data/logs/sync.log` | Timestamped summary + full pipeline output |
| `~/Library/Logs/novel-web-scraper/sync_launchd.log` | stdout/stderr from scheduled runs |

### Discord notifications (optional)

Create `.env.local` in the project directory:

```bash
DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
```

---

## Scheduling on macOS (launchd)

A launchd plist is included that runs `scripts/sync_all.sh` daily at **2:00 AM**.

### Load (enable)

```bash
cp launchd/com.scraper.sync.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.scraper.sync.plist
```

### Verify it is scheduled

```bash
launchctl list | grep com.scraper.sync
```

### Run immediately (without waiting for 2 AM)

```bash
launchctl start com.scraper.sync
```

### Unload (disable)

```bash
launchctl unload ~/Library/LaunchAgents/com.scraper.sync.plist
```

### Change the schedule

Edit `launchd/com.scraper.sync.plist` and update `StartCalendarInterval`:

```xml
<key>StartCalendarInterval</key>
<dict>
    <key>Hour</key>
    <integer>2</integer>    <!-- 0–23 -->
    <key>Minute</key>
    <integer>0</integer>
</dict>
```

Then reload:

```bash
launchctl unload ~/Library/LaunchAgents/com.scraper.sync.plist
cp launchd/com.scraper.sync.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.scraper.sync.plist
```

> **Note:** launchd only runs when your Mac is awake. If the Mac is asleep at 2 AM, the job is skipped until the next day. For reliable scheduling, consider keeping the Mac awake overnight or adjusting the time.

---

## Troubleshooting

```bash
# Check pipeline status
uv run scraper novels list
uv run scraper blogs status
uv run scraper raindrop status
uv run scraper docs status

# Retry failed items
uv run scraper <source> retry

# Medium cookies expired — refresh from browser (F12 → Application → Cookies → medium.com)
uv run scraper medium config set sid "NEW_SID"
uv run scraper medium config set uid "NEW_UID"

# Diagnose Raindrop failures
uv run scraper raindrop fix --json
```

---

## Project layout

```
src/scraper/
  cli.py            # `scraper <source> <command>` entry point
  paths.py          # PROJECT_ROOT, resolve_path/stored_path (nothing depends on the cwd)
  core/             # shared: config (TOML layering), db, http session, markdown (tables + HTML walker), obsidian (vault copy)
  sources/<source>/ # one package per source: config, db, manager, cli + client (or base/registry/sites for novels and docs)
tests/              # pytest: golden markdown snapshots, config, vault move, paths
scripts/sync_all.sh # daily pipeline (reads [sync] in config.toml)
launchd/            # macOS schedule (com.scraper.sync.plist, 2 AM daily)
docs/               # diagrams
data/db/            # DuckDB files (only novels.db is tracked in git)
data/staging/       # downloaded notes before they are copied to the vault (gitignored, can be GBs)
data/logs/          # sync.log (gitignored); launchd log is in ~/Library/Logs/novel-web-scraper/
config.toml         # defaults (committed); config.local.toml = machine overrides (gitignored)
```

**Vault safety:** `move` never overwrites a file already in the vault. If a note with the same name exists (e.g. you added wikilinks), it is kept and the new download is saved next to it as `<name> (new).md`.

Run the tests with `uv run pytest`.

---

For personal use only. Respect the original content creators and website terms of service.
