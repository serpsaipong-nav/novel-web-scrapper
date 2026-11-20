# Web Scraper Suite

Six scrapers that track content with DuckDB and sync to Obsidian. Always run via `uv run scraper <source> <command>` (installed console script; works from any directory).

## Scrapers

| Command | Source | DB | Tags |
|--------|--------|-----|------|
| `scraper novels` | Web novels (3 sites) | `data/db/novels.db` | `book/novel` |
| `scraper blogs` | Databricks blog + glossary | `data/db/blogs.db` | `clippings`, `databricks` |
| `scraper medium` | Medium RSS by username | `data/db/medium.db` | `clippings`, `medium` |
| `scraper raindrop` | Raindrop.io bookmarks | `data/db/raindrop.db` | `clippings`, `raindrop` |
| `scraper snowflake` | Snowflake blog | `data/db/snowflake.db` | `clippings`, `snowflake` |
| `scraper docs` | Docs sites (Snowflake, Soda, AWS, Databricks, Claude Code) | `data/db/docs.db` | `clippings`, `documentation` |

Each DB is separate because DuckDB is single-writer. Exception: Raindrop→Medium routing writes pending rows into `data/db/medium.db`.

---

## Novels (`scraper novels`)

### Supported sites
| Site | URL pattern |
|------|-------------|
| lightnovelstranslations.com | `.../novel/<slug>/` |
| freewebnovel.com | `.../<slug>.html` |
| novelbin.com | `.../b/<slug>/` |

### Commands
```bash
uv run scraper novels add --url "<URL>" --name "Novel Name"
uv run scraper novels remove "Novel Name"
uv run scraper novels list [--json]
uv run scraper novels check [--name "Novel"] [--json]
uv run scraper novels sync --all [--sequential]
uv run scraper novels sync --name "Novel Name"
uv run scraper novels move --all
uv run scraper novels scan-obsidian          # import from Obsidian folder
uv run scraper novels config show
uv run scraper novels config set obsidian_vault "/path"
uv run scraper novels config set scraper.max_workers 6
```

### Config (`config.toml` → `[paths]` + `[scraper]`)
```toml
[paths]
staging_dir = "data/staging/novels"
obsidian_vault = "/path/to/vault/Novels"
database = "data/db/novels.db"

[scraper]
delay = 1.5
max_workers = 4
max_retries = 3
parallel_delay_multiplier = 2.0
```

### DB schema
```sql
novels (id, name, slug, url, site, status, total_chapters, ...)
chapters (id, novel_id, chapter_num, title, file_path, in_obsidian, ...)
sync_logs (id, novel_id, checked_at, latest_available, new_chapters_found, ...)
```

### Adding new sites
1. Subclass `NovelScraper`, set `SITE` + `BASE_URL`
2. Implement `get_chapter_list(slug)`, `scrape_chapter_by_url(url)`, `get_novel_status(slug)`
3. Add to `SCRAPERS` dict + update `extract_slug_from_url()`

---

## Databricks Blog (`scraper blogs`)

Fetches Gatsby page-data JSON directly — no browser needed. Covers blog posts and glossary pages.

### Commands
```bash
uv run scraper blogs discover
uv run scraper blogs scrape [--parallel] [--workers 8] [--limit 50] [--slug "slug"]
uv run scraper blogs list [--status pending|downloaded|failed] [--json]
uv run scraper blogs status
uv run scraper blogs move --all
uv run scraper blogs retry                   # reset failed → pending
uv run scraper blogs config show
uv run scraper blogs config set obsidian_vault "/path"
```

### Config (`[blogs]`)
```toml
staging_dir = "data/staging/blogs"
obsidian_vault = ""
database = "data/db/blogs.db"
delay = 1.0
max_retries = 3
max_workers = 4
```

### DB schema
```sql
blog_posts (id, slug, url, title, author, publish_date, categories,
            word_count, char_count, file_path, status, downloaded_at,
            in_obsidian, moved_at, created_at, content_type)
blog_sync_logs (id, synced_at, total_in_sitemap, new_posts_found,
                posts_downloaded, posts_failed, status)
```
Statuses: `pending` → `downloaded` | `failed`. `content_type`: `blog` | `glossary`.

---

## Medium (`scraper medium`)

Uses RSS feed (`medium.com/feed/@username`). Discover stores full HTML in DB; scrape converts locally (no network needed).

### Commands
```bash
uv run scraper medium add-user USERNAME
uv run scraper medium remove-user USERNAME
uv run scraper medium discover [--user USERNAME]
uv run scraper medium scrape [--parallel] [--workers 8] [--limit N] [--slug "slug"]
uv run scraper medium list [--status ...] [--user USERNAME] [--json]
uv run scraper medium status [--user USERNAME]
uv run scraper medium move --all
uv run scraper medium retry
uv run scraper medium config set sid "COOKIE"    # for member-only posts
uv run scraper medium config set uid "COOKIE"
```

### Config (`[medium]`)
```toml
staging_dir = "data/staging/medium"
obsidian_vault = ""
database = "data/db/medium.db"
delay = 1.0
max_retries = 3
max_workers = 4
users = []          # tracked usernames (without @)
```

### DB schema
```sql
medium_posts (id, slug, username, url, title, author, description,
              publish_date, updated_date, categories, content_html,
              word_count, char_count, file_path, status, downloaded_at,
              in_obsidian, moved_at, created_at)
medium_sync_logs (id, synced_at, username, total_in_feed, new_posts_found,
                  posts_downloaded, posts_failed, status)
```

---

## Raindrop (`scraper raindrop`)

Fetches via Raindrop REST API. Medium URLs → routed to `data/db/medium.db`. YouTube URLs → transcript via `youtube-transcript-api`, saved to `YouTube/` subfolder with `youtube` tag.

### Commands
```bash
uv run scraper raindrop discover [--no-route-medium]
uv run scraper raindrop scrape [--parallel] [--workers 8] [--limit N] [--id ID]
uv run scraper raindrop list [--status pending|downloaded|failed|skipped_medium] [--json]
uv run scraper raindrop status
uv run scraper raindrop move --all
uv run scraper raindrop retry
uv run scraper raindrop fix [--json] [--id ID] [--limit N]   # diagnose failures
uv run scraper raindrop config set test_token "TOKEN"
uv run scraper raindrop config set obsidian_vault "/path"
uv run scraper raindrop config set route_medium false
```

API token: https://app.raindrop.io/settings/integrations → Create new app → Test token.

### Config (`[raindrop]`)
```toml
test_token = ""
staging_dir = "data/staging/raindrop"
obsidian_vault = ""
database = "data/db/raindrop.db"
delay = 1.0
max_retries = 3
max_workers = 4
route_medium = true
medium_domains = []    # extra Medium custom publication domains
```

### DB schema
```sql
raindrop_bookmarks (id, raindrop_id, url, title, domain, excerpt, note,
                    author, tags, bookmark_type, raindrop_created,
                    raindrop_updated, cover_url, word_count, char_count,
                    file_path, status, routed_to, downloaded_at,
                    in_obsidian, moved_at, created_at)
raindrop_sync_logs (id, synced_at, total_in_api, new_bookmarks_found,
                    bookmarks_downloaded, bookmarks_failed,
                    bookmarks_routed_medium, status)
```
Statuses: `pending` → `downloaded` | `failed` | `skipped_medium`.

---

## Snowflake Blog (`scraper snowflake`)

Discovers from Snowflake XML sitemap, scrapes HTML via BeautifulSoup.

### Commands
```bash
uv run scraper snowflake discover
uv run scraper snowflake scrape [--parallel] [--workers 8] [--limit N]
uv run scraper snowflake list [--status ...] [--json]
uv run scraper snowflake status
uv run scraper snowflake move --all
uv run scraper snowflake retry
uv run scraper snowflake config set obsidian_vault "/path"
```

### Config (`[snowflake]`)
```toml
staging_dir = "data/staging/snowflake"
obsidian_vault = ""
database = "data/db/snowflake.db"
delay = 1.5
max_retries = 3
max_workers = 4
```

### DB schema
```sql
snowflake_posts (id, slug, url, title, author, publish_date, categories,
                 word_count, char_count, file_path, status, downloaded_at,
                 in_obsidian, moved_at, created_at)
snowflake_sync_logs (id, synced_at, total_in_sitemap, new_posts_found,
                     posts_downloaded, posts_failed, status)
```

---

## Docs (`scraper docs`)

Shared DB across all doc sites. Site key distinguishes records.

### Supported sites
| Key | Label | URL | Discovery |
|-----|-------|-----|-----------|
| `snowflake` | Snowflake Docs | `https://docs.snowflake.com` | Next.js JSON |
| `soda` | Soda | `https://docs.soda.io` | Sitemap XML |
| `aws` | AWS | `https://docs.aws.amazon.com` | Sitemap XML (configurable paths) |
| `databricks` | Databricks Docs | `https://docs.databricks.com` | Sitemap XML |
| `claude-code` | Claude Code Docs | `https://code.claude.com/docs` | Sitemap XML |

### Commands
```bash
uv run scraper docs discover [--site KEY]
uv run scraper docs scrape [--parallel] [--workers 8] [--site KEY] [--limit N] [--slug PATH]
uv run scraper docs list [--site KEY] [--status ...] [--json]
uv run scraper docs status [--site KEY]
uv run scraper docs move --all [--site KEY]
uv run scraper docs retry [--site KEY]
uv run scraper docs config set obsidian_vault "/path"
uv run scraper docs config set aws_paths '["AmazonS3/latest/userguide"]'
uv run scraper docs config set databricks_paths '["aws/en"]'
```

### Config (`[docs]`)
```toml
staging_dir = "data/staging/docs"
obsidian_vault = ""
database = "data/db/docs.db"
delay = 1.0
max_retries = 3
max_workers = 4
aws_paths = []              # IMPORTANT: empty = 100k+ pages; set specific paths
databricks_paths = ["aws/en"]
```

### DB schema
```sql
doc_pages (id, site, slug, url, title, parent_path, word_count, char_count,
           file_path, status, error_reason, error_detail, downloaded_at,
           in_obsidian, moved_at, created_at)
doc_sync_logs (id, synced_at, site, total_discovered, new_pages_found,
               pages_downloaded, pages_failed, status)
```

### Adding new sites
1. Subclass `BaseSiteScraper`, decorate `@register_site('key')`
2. Set `SITE_KEY`, `SITE_LABEL`, `BASE_URL`
3. Implement `discover_pages()` → yields `{'slug', 'url', 'title'}`
4. Override `extra_tags(page)` for additional tags

---

## Daily Sync (`scripts/sync_all.sh`)

Runs all 6 pipelines in parallel via `bash & + wait`. Replaces Docker/n8n.

### Pipeline strategy
| Pipeline | Strategy | Scrape mode |
|----------|----------|-------------|
| Novels | `sync --all` (fetches each chapter list once, skips novels with nothing new) | Sequential |
| All others | Unconditional — discover + scrape + move every run | Parallel (4 workers) |

### Setup
```bash
# Set vault paths (save in config.local.toml)
uv run scraper novels config set obsidian_vault "/path/to/Novels"
uv run scraper blogs config set obsidian_vault "/path/to/Clippings"
uv run scraper medium config set obsidian_vault "/path/to/Clippings"
uv run scraper raindrop config set obsidian_vault "/path/to/Clippings"
uv run scraper snowflake config set obsidian_vault "/path/to/Clippings"
uv run scraper docs config set obsidian_vault "/path/to/Docs"

# API tokens
uv run scraper raindrop config set test_token "TOKEN"
uv run scraper medium config set sid "SID" && uv run scraper medium config set uid "UID"

# Test run
./scripts/sync_all.sh

# Schedule via launchd (daily 2 AM)
cp launchd/com.scraper.sync.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.scraper.sync.plist

# Discord webhook (optional) — create .env.local:
# DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
```

### Status values
`synced` (new chapters downloaded and moved), `no_new`, `done` (other pipelines), `partial` (some novels failed, e.g. `15 of 16 novels failed`), `failed`, `config_error`. A novel whose chapter list can't be fetched counts as failed, never as `no_new`; novels with no URL are skipped, not failed. `scraper novels sync` ends with `SYNC_SUMMARY ...` / `SYNC_FAILED ...` lines that `scripts/sync_all.sh` reads (covered by `tests/test_sync_reporting.py`).

### Logs
| File | Contents |
|------|----------|
| `data/logs/sync.log` | Timestamped summary + full pipeline output |
| `~/Library/Logs/novel-web-scraper/sync_launchd.log` | launchd stdout/stderr |

### Troubleshooting
```bash
# Per-pipeline status
uv run scraper novels list
uv run scraper blogs status
uv run scraper raindrop status
uv run scraper docs status

# Diagnose Raindrop failures
uv run scraper raindrop fix [--json]
uv run scraper raindrop retry

# Retry failed posts (any scraper)
uv run scraper <source> retry

# Medium cookies expired → refresh sid/uid from Chrome → F12 → Application → Cookies → medium.com
uv run scraper medium config set sid "NEW_SID"
uv run scraper medium config set uid "NEW_UID"
```

---

## Layout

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

Notes for changes:
- Paths in config are relative to the project root (see `paths.py`), never the cwd. DB `file_path` values are stored project-relative (`stored_path`) and read back with `resolve_path`.
- Goal: shared behaviour lives in `core/`; per-source modules hold only source-specific parsing and routing.
- Shared in `core/`: config, DB connect, HTTP session, vault copy/filename sanitizing, table conversion (lxml parse, own-cells-only, column cap), and the HTML walker used by blogs/medium/raindrop.
- Parsing note: the shared converters parse with lxml, which besides fixing tables also repairs unclosed `<p>`/`<li>` (previously merged into one item) and drops head-only tags such as `<title>` from fragments.
- Still duplicated per source (differences are real, or extraction is untested): frontmatter writing in `_save_post`, the `_scrape_parallel`/`_scrape_sequential` loops, status/list output, and the snowflake and docs HTML walkers (extra skip lists, `data:` images, nav stripping).
- After splitting modules, run `uv run --with pyflakes python -m pyflakes src/scraper | grep undefined` — unit tests don't exercise scrape paths, and this caught a cross-module `NameError`.
- HTML→markdown converters are pinned by golden snapshots in `tests/golden/`; update them deliberately (`UPDATE_GOLDEN=1` for the config snapshot).
- `novels.db` is tracked in git; the other DBs and all staging data are gitignored.
