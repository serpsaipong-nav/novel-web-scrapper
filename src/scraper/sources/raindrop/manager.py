import re
import sys
import json
import time
import signal
import threading
from pathlib import Path
from scraper.core.db import connect as connect_db
from scraper.core.obsidian import KEPT_EXISTING, copy_into_vault, kept_note, require_vault, safe_filename
from scraper.paths import resolve_path, stored_path
from scraper.core.progress import progress, report, say
from datetime import datetime
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from scraper.sources.raindrop.client import HAS_YOUTUBE_TRANSCRIPT
from scraper.sources.raindrop.config import Config
from scraper.sources.raindrop.db import RaindropDatabase
from scraper.sources.raindrop.client import RaindropScraper


class RaindropManager:
    """Orchestrates Raindrop bookmark scraping operations"""

    def __init__(self, config=None):
        self.config = config or Config()
        self.config.load()
        self.db = RaindropDatabase(self.config.database_path)
        self._shutdown = False

    def _get_scraper(self):
        """Create scraper instance (requires token)"""
        token = self.config.test_token
        if not token:
            print("Error: Raindrop API token not configured")
            print("Run: scraper raindrop config set test_token YOUR_TOKEN")
            print()
            print("To get a test token:")
            print("1. Go to https://app.raindrop.io/settings/integrations")
            print("2. Click 'Create new app'")
            print("3. Copy the 'Test token'")
            return None
        return RaindropScraper(token, self.config.medium_domains)

    def _setup_signal_handlers(self):
        """Setup graceful shutdown on Ctrl+C"""
        def handler(signum, frame):
            if self._shutdown:
                say("\nForce quit.")
                sys.exit(1)
            say("\nShutting down gracefully (press Ctrl+C again to force)...")
            self._shutdown = True
        signal.signal(signal.SIGINT, handler)

    def discover(self, route_medium=None):
        """Fetch bookmarks from Raindrop.io API and add to database.

        Medium URLs are optionally routed to the Medium scraper's database.
        """
        scraper = self._get_scraper()
        if not scraper:
            return

        if route_medium is None:
            route_medium = self.config.route_medium

        print("Fetching bookmarks from Raindrop.io...")
        items = scraper.fetch_all_bookmarks()

        if not items:
            print("No bookmarks found.")
            return

        print(f"Found {len(items)} bookmarks in Raindrop.io")

        new_count = 0
        routed_count = 0

        with self.db:
            for item in items:
                raindrop_id = item.get('_id')
                url = item.get('link', '')
                title = item.get('title', '')
                domain = item.get('domain', '')
                excerpt = item.get('excerpt', '')
                note = item.get('note', '')
                tags = item.get('tags', [])
                bookmark_type = item.get('type', '')
                cover_url = item.get('cover', '')

                created = item.get('created')
                updated = item.get('lastUpdate')

                if not raindrop_id or not url:
                    continue

                # Check if Medium URL and should be routed
                if route_medium and scraper.is_medium_url(url):
                    added = self.db.add_bookmark(
                        raindrop_id=raindrop_id, url=url, title=title,
                        domain=domain, excerpt=excerpt, note=note,
                        tags=tags, bookmark_type=bookmark_type,
                        raindrop_created=created, raindrop_updated=updated,
                        cover_url=cover_url,
                    )
                    if added:
                        self.db.update_bookmark(raindrop_id, status='skipped_medium', routed_to='medium')
                        self._route_to_medium(url, title, scraper)
                        routed_count += 1
                        new_count += 1
                    continue

                added = self.db.add_bookmark(
                    raindrop_id=raindrop_id, url=url, title=title,
                    domain=domain, excerpt=excerpt, note=note,
                    tags=tags, bookmark_type=bookmark_type,
                    raindrop_created=created, raindrop_updated=updated,
                    cover_url=cover_url,
                )
                if added:
                    new_count += 1

            counts = self.db.get_counts()
            self.db.add_sync_log(
                len(items), new_count, 0, 0, routed_count, 'discovered'
            )

        print(f"New bookmarks added: {new_count}")
        if routed_count:
            print(f"  Routed to Medium scraper: {routed_count}")
        print(f"Total in database: {counts.get('total', 0)}")
        print(f"  Pending: {counts.get('pending', 0)}")
        print(f"  Downloaded: {counts.get('downloaded', 0)}")
        print(f"  Failed: {counts.get('failed', 0)}")
        print(f"  Skipped (Medium): {counts.get('skipped_medium', 0)}")

    def _route_to_medium(self, url, title, scraper):
        """Insert a Medium URL into the medium_posts database."""
        medium_db_path = self.config.get_medium_database()
        slug = scraper._extract_medium_slug(url)
        if not slug:
            return

        try:
            parsed = urlparse(url)
            hostname = parsed.hostname or ''
            # Extract username from path for medium.com URLs
            path_parts = parsed.path.strip('/').split('/')
            if hostname == 'medium.com' and path_parts and path_parts[0].startswith('@'):
                username = path_parts[0].lstrip('@')
            else:
                username = '_raindrop_import'

            conn = connect_db(medium_db_path)
            # Ensure table exists
            conn.execute("""
                CREATE TABLE IF NOT EXISTS medium_posts (
                    id INTEGER PRIMARY KEY,
                    slug VARCHAR NOT NULL UNIQUE,
                    username VARCHAR NOT NULL,
                    url VARCHAR NOT NULL,
                    title VARCHAR,
                    author VARCHAR,
                    description VARCHAR,
                    publish_date DATE,
                    updated_date DATE,
                    categories VARCHAR,
                    content_html TEXT,
                    word_count INTEGER,
                    char_count INTEGER,
                    file_path VARCHAR,
                    status VARCHAR DEFAULT 'pending',
                    downloaded_at TIMESTAMP,
                    in_obsidian BOOLEAN DEFAULT FALSE,
                    moved_at TIMESTAMP,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE SEQUENCE IF NOT EXISTS medium_posts_id_seq
            """)
            conn.execute("""
                INSERT INTO medium_posts (id, slug, username, url, title)
                VALUES (nextval('medium_posts_id_seq'), ?, ?, ?, ?)
            """, [slug, username, url, title])
            conn.close()
        except duckdb.ConstraintException:
            # Duplicate slug — already in Medium DB
            try:
                conn.close()
            except Exception:
                pass
        except Exception as e:
            print(f"  Warning: Could not route to Medium DB: {e}")
            try:
                conn.close()
            except Exception:
                pass

    def scrape(self, bookmark_id=None, limit=None, parallel=False):
        """Scrape web pages for pending bookmarks"""
        self._setup_signal_handlers()

        scraper = self._get_scraper()
        if not scraper:
            return

        with self.db:
            if bookmark_id:
                bookmark = self.db.get_bookmark(bookmark_id)
                if not bookmark:
                    print(f"Error: Bookmark with raindrop_id '{bookmark_id}' not found")
                    return
                bookmarks = [bookmark]
            else:
                bookmarks = self.db.get_bookmarks(status='pending', limit=limit)

        if not bookmarks:
            print("No pending bookmarks to scrape.")
            return

        if parallel and not bookmark_id:
            self._scrape_parallel(bookmarks, scraper)
        else:
            self._scrape_sequential(bookmarks, scraper)

    def _scrape_sequential(self, bookmarks, scraper):
        """Scrape bookmarks one at a time"""
        print(f"Scraping {len(bookmarks)} bookmarks (sequential)")
        print(f"Delay between requests: {self.config.delay}s")
        print()

        successful = 0
        failed = 0

        bar = progress(len(bookmarks), "Scraping", "bookmark")
        for i, bm in enumerate(bookmarks):
            if self._shutdown:
                say("\nStopping due to shutdown request.")
                break

            title_display = (bm.get('title') or bm['url'])[:60]
            prefix = f"[{i+1}/{len(bookmarks)}] {title_display}..."

            if HAS_YOUTUBE_TRANSCRIPT and scraper.is_youtube_url(bm['url']):
                result = scraper.fetch_youtube_content(
                    bm['url'], retries=self.config.max_retries
                )
            else:
                result = scraper.fetch_page_content(
                    bm['url'], retries=self.config.max_retries
                )

            if result and not result.get('error') and result.get('content') and len(result['content']) >= 100:
                filepath = self._save_bookmark(bm, result)

                word_count = len(result['content'].split())
                char_count = len(result['content'])

                with self.db:
                    self.db.update_bookmark(
                        bm['raindrop_id'],
                        title=result['title'] or bm.get('title'),
                        author=result.get('author'),
                        word_count=word_count,
                        char_count=char_count,
                        file_path=filepath,
                        status='downloaded',
                        downloaded_at=datetime.now(),
                    )

                report(bar, f"{prefix} OK ({word_count} words)")
                successful += 1
            else:
                error_reason = result.get('reason', 'unknown') if result else 'unknown'
                error_detail = result.get('detail', '') if result else ''
                error_html = result.get('html', '') if result else ''
                with self.db:
                    self.db.update_bookmark(
                        bm['raindrop_id'],
                        status='failed',
                        error_reason=error_reason,
                        error_detail=error_detail,
                        error_html=error_html,
                    )
                report(bar, f"{prefix} FAILED ({error_reason})", ok=False)
                failed += 1

            if i < len(bookmarks) - 1 and not self._shutdown:
                time.sleep(self.config.delay)

        bar.close()

        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(0, 0, successful, failed, 0, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _scrape_parallel(self, bookmarks, scraper):
        """Scrape bookmarks in parallel using ThreadPoolExecutor"""
        max_workers = self.config.max_workers
        delay = self.config.delay

        print(f"Scraping {len(bookmarks)} bookmarks (parallel, {max_workers} workers)")
        print(f"Delay between requests: {delay}s per worker")
        print()

        successful = 0
        failed = 0
        counter_lock = threading.Lock()
        completed = 0

        def _fetch_bookmark(bm):
            nonlocal completed

            if self._shutdown:
                return None

            if HAS_YOUTUBE_TRANSCRIPT and scraper.is_youtube_url(bm['url']):
                result = scraper.fetch_youtube_content(
                    bm['url'], retries=self.config.max_retries
                )
            else:
                result = scraper.fetch_page_content(
                    bm['url'], retries=self.config.max_retries
                )

            with counter_lock:
                completed += 1
                idx = completed

            title_display = (bm.get('title') or bm['url'])[:60]

            if result and not result.get('error') and result.get('content') and len(result['content']) >= 100:
                filepath = self._save_bookmark(bm, result)
                word_count = len(result['content'].split())
                char_count = len(result['content'])

                report(bar, f"[{idx}/{len(bookmarks)}] {title_display}... OK ({word_count} words)")

                time.sleep(delay)
                return {
                    'raindrop_id': bm['raindrop_id'],
                    'success': True,
                    'result': result,
                    'title': bm.get('title'),
                    'filepath': filepath,
                    'word_count': word_count,
                    'char_count': char_count,
                }
            else:
                error_reason = result.get('reason', 'unknown') if result else 'unknown'
                report(bar, f"[{idx}/{len(bookmarks)}] {title_display}... FAILED ({error_reason})", ok=False)

                time.sleep(delay)
                return {
                    'raindrop_id': bm['raindrop_id'],
                    'success': False,
                    'error_reason': error_reason,
                    'error_detail': result.get('detail', '') if result else '',
                    'error_html': result.get('html', '') if result else '',
                }

        bar = progress(len(bookmarks), "Scraping", "bookmark")
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for bm in bookmarks:
                if self._shutdown:
                    break
                future = executor.submit(_fetch_bookmark, bm)
                futures[future] = bm

            for future in as_completed(futures):
                if self._shutdown:
                    executor.shutdown(wait=False, cancel_futures=True)
                    break

                outcome = future.result()
                if outcome is None:
                    continue

                if outcome['success']:
                    r = outcome['result']
                    with self.db:
                        self.db.update_bookmark(
                            outcome['raindrop_id'],
                            title=r['title'] or outcome.get('title'),
                            author=r.get('author'),
                            word_count=outcome['word_count'],
                            char_count=outcome['char_count'],
                            file_path=outcome['filepath'],
                            status='downloaded',
                            downloaded_at=datetime.now(),
                        )
                    successful += 1
                else:
                    with self.db:
                        self.db.update_bookmark(
                            outcome['raindrop_id'],
                            status='failed',
                            error_reason=outcome.get('error_reason', 'unknown'),
                            error_detail=outcome.get('error_detail', ''),
                            error_html=outcome.get('error_html', ''),
                        )
                    failed += 1

        bar.close()

        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(0, 0, successful, failed, 0, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _is_youtube_bookmark(self, bookmark):
        """Check if a bookmark URL is a YouTube video."""
        url = bookmark.get('url', '')
        try:
            parsed = urlparse(url)
            hostname = parsed.hostname or ''
        except Exception:
            return False
        return hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be')

    def _save_bookmark(self, bookmark, result):
        """Save a bookmark as Obsidian markdown with merged tags."""
        is_youtube = self._is_youtube_bookmark(bookmark)
        subfolder = 'YouTube' if is_youtube else 'Raindrop'
        output_dir = Path(self.config.staging_dir) / subfolder
        output_dir.mkdir(parents=True, exist_ok=True)

        title = result.get('title') or bookmark.get('title') or 'Untitled'
        safe_title = safe_filename(title)
        safe_title = re.sub(r'\s+', ' ', safe_title).strip()
        if len(safe_title) > 200:
            safe_title = safe_title[:200]
        filepath = output_dir / f"{safe_title}.md"

        yaml_title = title.replace('"', '\\"')
        url = bookmark.get('url', '')
        date = result.get('date') or ''
        today = datetime.now().strftime('%Y-%m-%d')
        description = (result.get('description') or bookmark.get('excerpt') or '').replace('"', '\\"')
        author = result.get('author') or ''

        # Merge tags: base tags + Raindrop user tags
        base_tags = ['clippings', 'raindrop']
        if is_youtube:
            base_tags.append('youtube')
        user_tags_raw = bookmark.get('tags')
        user_tags = []
        if user_tags_raw:
            if isinstance(user_tags_raw, str):
                try:
                    user_tags = json.loads(user_tags_raw)
                except (json.JSONDecodeError, TypeError):
                    user_tags = []
            elif isinstance(user_tags_raw, list):
                user_tags = user_tags_raw

        all_tags = base_tags + [t for t in user_tags if t not in base_tags]

        # Build frontmatter
        fm = []
        fm.append('---')
        fm.append(f'title: "{yaml_title}"')
        fm.append(f'source: "{url}"')
        if author:
            fm.append('author:')
            fm.append(f'  - "[[{author}]]"')
        if date:
            fm.append(f'published: {date}')
        fm.append(f'created: {today}')
        if description:
            fm.append(f'description: "{description}"')
        fm.append('tags:')
        for tag in all_tags:
            fm.append(f'  - "{tag}"')
        fm.append('---')

        body_parts = ['\n'.join(fm)]
        body_parts.append('')
        body_parts.append(result['content'])
        body_parts.append('')

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(body_parts))

        return stored_path(filepath)

    def list_bookmarks(self, status=None, json_output=False):
        """List bookmarks"""
        with self.db:
            bookmarks = self.db.get_bookmarks(status=status)

        if json_output:
            print(json.dumps(bookmarks, indent=2, default=str))
            return bookmarks

        if not bookmarks:
            print(f"No bookmarks found{f' with status={status}' if status else ''}.")
            return []

        print(f"\n{'ID':<6} {'Status':<16} {'Domain':<30} {'Title'}")
        print('-' * 100)
        for b in bookmarks:
            title = (b.get('title') or '')[:40]
            domain = (b.get('domain') or '')[:29]
            print(f"{b['id']:<6} {b['status']:<16} {domain:<30} {title}")
        print(f"\nTotal: {len(bookmarks)}")
        return bookmarks

    def show_status(self):
        """Show summary statistics"""
        with self.db:
            counts = self.db.get_counts()

        total = counts.get('total', 0)
        pending = counts.get('pending', 0)
        downloaded = counts.get('downloaded', 0)
        failed = counts.get('failed', 0)
        skipped = counts.get('skipped_medium', 0)

        print(f"\nRaindrop Bookmark Scraper Status")
        print(f"{'='*40}")
        print(f"Total bookmarks:  {total}")
        print(f"  Pending:        {pending}")
        print(f"  Downloaded:     {downloaded}")
        print(f"  Failed:         {failed}")
        print(f"  Skipped (Medium): {skipped}")

        if total > 0:
            pct = (downloaded / total) * 100
            print(f"\nProgress: {pct:.1f}%")

        print()

    def move_to_obsidian(self, all_bookmarks=False):
        """Move downloaded bookmarks to Obsidian vault (existing vault files are never overwritten)"""
        obsidian_path = require_vault(self.config.obsidian_vault,
                                      "scraper raindrop config set obsidian_vault /path/to/vault")
        if not obsidian_path:
            return

        with self.db:
            bookmarks = self.db.get_unmoved_bookmarks()

        if not bookmarks:
            print("No bookmarks to move (all already in Obsidian or none downloaded).")
            return

        moved_ids = []
        kept = 0
        for bm in bookmarks:
            src_file = Path(resolve_path(bm['file_path']))
            if src_file.exists():
                # Route YouTube files to YouTube subfolder, others to Raindrop
                subfolder = 'YouTube' if '/YouTube/' in bm['file_path'] else 'Raindrop'
                outcome = copy_into_vault(src_file, obsidian_path / subfolder / src_file.name)
                kept += outcome == KEPT_EXISTING
                moved_ids.append(bm['raindrop_id'])

        with self.db:
            self.db.mark_moved(moved_ids)

        print(f"Moved {len(moved_ids)} bookmarks to: {obsidian_path}{kept_note(kept)}")

    def retry_failed(self):
        """Reset failed bookmarks to pending"""
        with self.db:
            count = self.db.reset_failed()
        print(f"Reset failed bookmarks. Pending count: {count}")

    def show_fix_report(self, raindrop_id=None, limit=None, json_output=False, auto=False):
        """Show detailed report of failed bookmarks for LLM consumption"""
        if auto:
            ollama_url = self.config.get('ollama_url', '')
            if not ollama_url:
                print("Auto-fix via Ollama not yet configured.")
                print("Set ollama_url in config to enable: config set ollama_url http://localhost:11434")
                return
            print("Auto-fix via Ollama is not yet implemented.")
            return

        with self.db:
            failed = self.db.get_failed_bookmarks(raindrop_id=raindrop_id, limit=limit)

        if json_output:
            print(json.dumps(failed, indent=2, default=str))
            return

        if not failed:
            print("No failed bookmarks.")
            return

        print(f"Failed Bookmarks Report ({len(failed)} bookmarks)")
        print("=" * 50)
        print()

        for i, bm in enumerate(failed, 1):
            title = bm.get('title') or '(untitled)'
            print(f"#{i}: {title}")
            print(f"    URL: {bm['url']}")
            print(f"    Reason: {bm.get('error_reason') or 'unknown'}")
            if bm.get('error_detail'):
                print(f"    Detail: {bm['error_detail']}")
            if bm.get('error_html'):
                preview = bm['error_html'][:200]
                print(f"    HTML preview: {preview}")
            print("    ---")
            print()

    def show_config(self):
        """Display current configuration"""
        print(f"Config file: {self.config.config_file}")
        print(f"Local config: {self.config.local_config_file}")
        print()
        print(f"test_token:      {'(set)' if self.config.test_token else '(not set)'}")
        print(f"staging_dir:     {self.config.staging_dir}")
        print(f"obsidian_vault:  {self.config.obsidian_vault or '(not set)'}")
        print(f"database:        {self.config.database_path}")
        print(f"delay:           {self.config.delay}")
        print(f"max_retries:     {self.config.max_retries}")
        print(f"max_workers:     {self.config.max_workers}")
        print(f"route_medium:    {self.config.route_medium}")
        print(f"medium_domains:  {self.config.medium_domains or '(defaults only)'}")
        print(f"ollama_url:      {self.config.get('ollama_url') or '(not set)'}")
        print(f"ollama_model:    {self.config.get('ollama_model') or '(not set)'}")

    def set_config(self, key, value):
        """Set a configuration value"""
        if value.lower() in ('true', 'false'):
            value = value.lower() == 'true'
        else:
            try:
                if '.' in value:
                    value = float(value)
                else:
                    value = int(value)
            except ValueError:
                pass

        self.config.set(key, value)
        print(f"Set raindrop.{key} = {value}")
