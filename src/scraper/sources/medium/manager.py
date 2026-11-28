import re
import sys
import json
import time
import signal
import threading
from pathlib import Path
from scraper.core.obsidian import KEPT_EXISTING, copy_into_vault, kept_note, require_vault, safe_filename
from scraper.paths import resolve_path, stored_path
from scraper.core.progress import progress, report, say
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from scraper.sources.medium.config import Config
from scraper.sources.medium.db import MediumDatabase
from scraper.sources.medium.client import MediumScraper


class MediumManager:
    """Orchestrates Medium blog scraping operations"""

    def __init__(self, config=None):
        self.config = config or Config()
        self.config.load()
        self.db = MediumDatabase(self.config.database_path)
        self.scraper = MediumScraper(
            sid=self.config.sid or None,
            uid=self.config.uid or None,
        )
        self._shutdown = False

    def _setup_signal_handlers(self):
        """Setup graceful shutdown on Ctrl+C"""
        def handler(signum, frame):
            if self._shutdown:
                say("\nForce quit.")
                sys.exit(1)
            say("\nShutting down gracefully (press Ctrl+C again to force)...")
            self._shutdown = True
        signal.signal(signal.SIGINT, handler)

    def add_user(self, username):
        """Add a Medium username to track"""
        username = username.lstrip('@')
        users = list(self.config.users)
        if username in users:
            print(f"User @{username} is already tracked.")
            return
        users.append(username)
        self.config.set('users', users)
        print(f"Added @{username} to tracked users.")
        print(f"Tracked users: {', '.join('@' + u for u in users)}")

    def remove_user(self, username):
        """Remove a Medium username from tracking"""
        username = username.lstrip('@')
        users = list(self.config.users)
        if username not in users:
            print(f"User @{username} is not tracked.")
            return
        users.remove(username)
        self.config.set('users', users)
        print(f"Removed @{username} from tracked users.")
        if users:
            print(f"Remaining users: {', '.join('@' + u for u in users)}")
        else:
            print("No tracked users remaining.")

    def discover(self, username=None):
        """Fetch RSS feed and add new posts to database"""
        users = [username.lstrip('@')] if username else self.config.users
        if not users:
            print("No users to discover. Add a user first:")
            print("  scraper medium add-user <username>")
            return

        total_new = 0
        for user in users:
            print(f"\nDiscovering posts for @{user}...")
            posts = self.scraper.fetch_feed_posts(user)

            if not posts:
                print(f"  No posts found for @{user}")
                continue

            new_count = 0
            with self.db:
                for post in posts:
                    added = self.db.add_post(
                        slug=post['slug'],
                        username=post['username'],
                        url=post['url'],
                        title=post['title'],
                        author=post['author'],
                        description=post['description'],
                        publish_date=post['publish_date'],
                        updated_date=post['updated_date'],
                        categories=post['categories'],
                        content_html=post['content_html'],
                    )
                    if added:
                        new_count += 1

                self.db.add_sync_log(user, len(posts), new_count, 0, 0, 'discovered')

            print(f"  New posts added: {new_count}")
            total_new += new_count

        with self.db:
            counts = self.db.get_counts()
        print(f"\nTotal in database: {counts.get('total', 0)}")
        print(f"  Pending: {counts.get('pending', 0)}")
        print(f"  Downloaded: {counts.get('downloaded', 0)}")
        print(f"  Failed: {counts.get('failed', 0)}")

    def scrape(self, slug=None, limit=None, parallel=False):
        """Convert pending posts from stored HTML to markdown files"""
        self._setup_signal_handlers()

        with self.db:
            if slug:
                post = self.db.get_post(slug)
                if not post:
                    print(f"Error: Post with slug '{slug}' not found")
                    print("Run 'discover' first to populate the database")
                    return
                posts = [post]
            else:
                posts = self.db.get_posts(status='pending', limit=limit)

        if not posts:
            print("No pending posts to scrape.")
            return

        if parallel and not slug:
            self._scrape_parallel(posts)
        else:
            self._scrape_sequential(posts)

    def _scrape_sequential(self, posts):
        """Convert posts one at a time"""
        print(f"Scraping {len(posts)} Medium posts (sequential)")
        print(f"Delay between requests: {self.config.delay}s")
        print()

        successful = 0
        failed = 0
        fetched_from_web = 0

        bar = progress(len(posts), "Scraping", "post")
        for i, post in enumerate(posts):
            if self._shutdown:
                say("\nStopping due to shutdown request.")
                break

            slug = post['slug']
            prefix = f"[{i+1}/{len(posts)}] {slug}..."

            # Get full post data (with content_html) if we don't have it
            with self.db:
                full_post = self.db.get_post(slug)

            content_html = full_post.get('content_html') if full_post else None
            content = self.scraper.parse_post_from_html(content_html)

            # Fallback: try GraphQL API (authenticated, full member content)
            if not content and full_post:
                post_id = self.scraper._extract_post_id(full_post['url'])
                if post_id:
                    content = self.scraper.fetch_post_graphql(
                        post_id, retries=self.config.max_retries
                    )
                    if content:
                        fetched_from_web += 1

            # Fallback: fetch page HTML (unauthenticated preview)
            if not content and full_post:
                fetched_html = self.scraper.fetch_post_content(
                    full_post['url'], retries=self.config.max_retries
                )
                if fetched_html:
                    content = self.scraper.parse_post_from_html(fetched_html)
                    if content:
                        fetched_from_web += 1

            if content:
                filepath = self._save_post(full_post, content)

                word_count = len(content.split())
                char_count = len(content)

                with self.db:
                    self.db.update_post(
                        slug,
                        word_count=word_count,
                        char_count=char_count,
                        file_path=filepath,
                        status='downloaded',
                        downloaded_at=datetime.now(),
                    )

                report(bar, f"{prefix} OK ({word_count} words)")
                successful += 1
            else:
                with self.db:
                    self.db.update_post(slug, status='failed')
                report(bar, f"{prefix} FAILED (no content)", ok=False)
                failed += 1

            if i < len(posts) - 1 and not self._shutdown:
                time.sleep(self.config.delay)

        bar.close()

        # Log sync
        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(None, 0, 0, successful, failed, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")
        if fetched_from_web > 0:
            print(f"  ({fetched_from_web} fetched from web, rest from RSS cache)")

    def _scrape_parallel(self, posts):
        """Download posts in parallel using ThreadPoolExecutor.

        HTTP fetching and file saving run in parallel threads.
        DB writes are serialized on the main thread to avoid DuckDB
        concurrency issues.
        """
        max_workers = self.config.max_workers
        delay = self.config.delay

        print(f"Scraping {len(posts)} Medium posts (parallel, {max_workers} workers)")
        print(f"Delay between requests: {delay}s per worker")
        print()

        successful = 0
        failed = 0
        counter_lock = threading.Lock()
        completed = 0

        # Pre-fetch full post data (including content_html) on main thread
        # DuckDB connections are not thread-safe, so all DB reads happen here
        full_posts = {}
        with self.db:
            for p in posts:
                full_posts[p['slug']] = self.db.get_post(p['slug'])

        def _fetch_post(post):
            """Fetch and convert a single post (no DB writes)."""
            nonlocal completed

            if self._shutdown:
                return None

            slug = post['slug']
            full_post = full_posts.get(slug)

            content_html = full_post.get('content_html') if full_post else None
            content = self.scraper.parse_post_from_html(content_html)
            fetched_html = None

            # Fallback: try GraphQL API (authenticated, full content)
            if not content and full_post:
                post_id = self.scraper._extract_post_id(full_post['url'])
                if post_id:
                    content = self.scraper.fetch_post_graphql(
                        post_id, retries=self.config.max_retries
                    )

            # Fallback: fetch page HTML (unauthenticated preview)
            if not content and full_post:
                fetched_html = self.scraper.fetch_post_content(
                    full_post['url'], retries=self.config.max_retries
                )
                if fetched_html:
                    content = self.scraper.parse_post_from_html(fetched_html)

            with counter_lock:
                completed += 1
                idx = completed

            if content:
                filepath = self._save_post(full_post, content)
                word_count = len(content.split())
                char_count = len(content)

                report(bar, f"[{idx}/{len(posts)}] {slug}... OK ({word_count} words)")

                time.sleep(delay)
                return {
                    'slug': slug,
                    'success': True,
                    'filepath': filepath,
                    'word_count': word_count,
                    'char_count': char_count,
                    'fetched_html': fetched_html,
                }
            else:
                report(bar, f"[{idx}/{len(posts)}] {slug}... FAILED (no content)", ok=False)

                time.sleep(delay)
                return {
                    'slug': slug,
                    'success': False,
                }

        bar = progress(len(posts), "Scraping", "post")
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for post in posts:
                if self._shutdown:
                    break
                future = executor.submit(_fetch_post, post)
                futures[future] = post

            for future in as_completed(futures):
                if self._shutdown:
                    executor.shutdown(wait=False, cancel_futures=True)
                    break

                outcome = future.result()
                if outcome is None:
                    continue

                if outcome['success']:
                    with self.db:
                        if outcome.get('fetched_html'):
                            self.db.update_post(
                                outcome['slug'],
                                content_html=outcome['fetched_html'],
                            )
                        self.db.update_post(
                            outcome['slug'],
                            word_count=outcome['word_count'],
                            char_count=outcome['char_count'],
                            file_path=outcome['filepath'],
                            status='downloaded',
                            downloaded_at=datetime.now(),
                        )
                    successful += 1
                else:
                    with self.db:
                        self.db.update_post(outcome['slug'], status='failed')
                    failed += 1

        bar.close()

        # Log sync
        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(None, 0, 0, successful, failed, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _save_post(self, post, content):
        """Save a Medium post as Obsidian markdown.

        Format matches existing Obsidian clippings with:
        - Title-based filename
        - Author as wikilink in YAML list
        - published/created date fields
        - description
        - tags: clippings, medium
        """
        output_dir = Path(self.config.staging_dir) / 'Medium'
        output_dir.mkdir(parents=True, exist_ok=True)

        # Filename based on title (sanitized)
        title = post.get('title') or post['slug']
        safe_title = safe_filename(title)
        safe_title = re.sub(r'\s+', ' ', safe_title).strip()
        filepath = output_dir / f"{safe_title}.md"

        # Escape quotes in title for YAML
        yaml_title = title.replace('"', '\\"')

        date = str(post.get('publish_date') or '')[:10]
        today = datetime.now().strftime('%Y-%m-%d')
        description = (post.get('description') or '').replace('"', '\\"')

        # Build frontmatter
        fm = []
        fm.append('---')
        fm.append(f'title: "{yaml_title}"')
        fm.append(f'source: "{post["url"]}"')

        # Author as wikilink
        author = post.get('author')
        if author:
            fm.append('author:')
            fm.append(f'  - "[[{author}]]"')

        if date:
            fm.append(f'published: {date}')
        fm.append(f'created: {today}')
        if description:
            fm.append(f'description: "{description}"')
        fm.append('tags:')
        fm.append('  - "clippings"')
        fm.append('  - "medium"')
        fm.append('---')

        # Build body
        body_parts = ['\n'.join(fm)]

        # Main content
        body_parts.append('')
        body_parts.append(content)
        body_parts.append('')

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(body_parts))

        return stored_path(filepath)

    def list_posts(self, status=None, username=None, json_output=False):
        """List Medium posts"""
        with self.db:
            posts = self.db.get_posts(status=status, username=username)

        if json_output:
            print(json.dumps(posts, indent=2, default=str))
            return posts

        if not posts:
            filters = []
            if status:
                filters.append(f'status={status}')
            if username:
                filters.append(f'user=@{username}')
            filter_str = f" ({', '.join(filters)})" if filters else ''
            print(f"No posts found{filter_str}.")
            return []

        print(f"\n{'ID':<6} {'Status':<12} {'User':<16} {'Date':<12} {'Title'}")
        print('-' * 100)
        for p in posts:
            title = (p.get('title') or '')[:45]
            date = str(p.get('publish_date') or '')[:10]
            user = (p.get('username') or '')[:15]
            print(f"{p['id']:<6} {p['status']:<12} @{user:<15} {date:<12} {title}")
        print(f"\nTotal: {len(posts)}")
        return posts

    def show_status(self, username=None):
        """Show summary statistics"""
        with self.db:
            counts = self.db.get_counts(username=username)

        total = counts.get('total', 0)
        pending = counts.get('pending', 0)
        downloaded = counts.get('downloaded', 0)
        failed = counts.get('failed', 0)

        header = f"Medium Scraper Status"
        if username:
            header += f" (@{username})"
        print(f"\n{header}")
        print(f"{'='*40}")
        print(f"Total posts:    {total}")
        print(f"  Pending:      {pending}")
        print(f"  Downloaded:   {downloaded}")
        print(f"  Failed:       {failed}")

        if total > 0:
            pct = (downloaded / total) * 100
            print(f"\nProgress: {pct:.1f}%")

        # Show tracked users
        users = self.config.users
        if users:
            print(f"\nTracked users: {', '.join('@' + u for u in users)}")
        else:
            print(f"\nNo tracked users. Add one with: add-user <username>")

        print()

    def move_to_obsidian(self, all_posts=False):
        """Move downloaded posts to Obsidian vault (existing vault files are never overwritten)"""
        obsidian_path = require_vault(self.config.obsidian_vault,
                                      "scraper medium config set obsidian_vault /path/to/vault")
        if not obsidian_path:
            return

        dst_dir = obsidian_path / 'Medium'

        with self.db:
            posts = self.db.get_unmoved_posts()

        if not posts:
            print("No posts to move (all already in Obsidian or none downloaded).")
            return

        moved_slugs = []
        kept = 0
        for post in posts:
            src_file = Path(resolve_path(post['file_path']))
            if src_file.exists():
                outcome = copy_into_vault(src_file, dst_dir / src_file.name)
                kept += outcome == KEPT_EXISTING
                moved_slugs.append(post['slug'])

        with self.db:
            self.db.mark_moved(moved_slugs)

        print(f"Moved {len(moved_slugs)} posts to: {dst_dir}{kept_note(kept)}")

    def retry_failed(self):
        """Reset failed posts to pending"""
        with self.db:
            count = self.db.reset_failed()
        print(f"Reset failed posts. Pending count: {count}")

    # -------------------------------------------------------------------------
    # Series linking
    # -------------------------------------------------------------------------

    ROMAN = {'I': 1, 'II': 2, 'III': 3, 'IV': 4, 'V': 5,
             'VI': 6, 'VII': 7, 'VIII': 8, 'IX': 9, 'X': 10}

    _SERIES_PATTERNS = [
        # "… Part I of II", "… Part II of III"  (separator optional)
        re.compile(r'^(.*?)\s*[:\-\u2014\u2013]?\s*Part\s+(I{1,3}V?|VI{0,3}|IX|X)\s+of\s+\w+\s*$', re.IGNORECASE),
        # "… Part I", "… Part II"  (no total)
        re.compile(r'^(.*?)\s*[:\-\u2014\u2013]\s*Part\s+(I{1,3}V?|VI{0,3}|IX|X)\s*$', re.IGNORECASE),
        # "… Part 1 of 3", "… Part 2"  (arabic)
        re.compile(r'^(.*?)\s*[:\-\u2014\u2013]\s*Part\s+(\d+)(?:\s+of\s+\d+)?\s*$', re.IGNORECASE),
        # "(Part I)" or "(Part 1)" at end
        re.compile(r'^(.*?)\s*\(Part\s+(I{1,3}V?|VI{0,3}|IX|X|\d+)\)\s*$', re.IGNORECASE),
    ]

    def _detect_series(self, title):
        """Return (base_title, part_num) if title is part of a multi-part series, else None."""
        for pattern in self._SERIES_PATTERNS:
            m = pattern.match(title.strip())
            if m:
                base, part_str = m.group(1).strip(), m.group(2).upper()
                if part_str in self.ROMAN:
                    part_num = self.ROMAN[part_str]
                else:
                    try:
                        part_num = int(part_str)
                    except ValueError:
                        continue
                return base, part_num
        return None

    @staticmethod
    def _safe_filename(title):
        s = safe_filename(title)
        return re.sub(r'\s+', ' ', s).strip()

    def link_series(self, vault=False):
        """Detect multi-part series among downloaded posts and insert Obsidian wiki links.

        Operates on staging_dir by default; pass vault=True to also patch files
        already moved to the Obsidian vault.
        """
        dirs_to_check = [Path(self.config.staging_dir) / 'Medium']
        if vault and self.config.obsidian_vault:
            dirs_to_check.append(Path(self.config.obsidian_vault).expanduser() / 'Medium')

        with self.db:
            posts = self.db.get_posts(status='downloaded')

        if not posts:
            print("No downloaded posts found.")
            return

        # Group by detected series base title
        series: dict[str, list[tuple[int, dict, str]]] = {}
        unmatched = 0
        for post in posts:
            title = post.get('title') or ''
            result = self._detect_series(title)
            if result:
                base, part_num = result
                series.setdefault(base, []).append((part_num, post, title))
            else:
                unmatched += 1

        multi = {b: parts for b, parts in series.items() if len(parts) >= 2}
        if not multi:
            print(f"No multi-part series detected among {len(posts)} posts ({unmatched} unmatched).")
            return

        total_linked = 0
        for base_title, parts in multi.items():
            parts.sort(key=lambda x: x[0])
            print(f"\nSeries: {base_title!r}  ({len(parts)} parts)")

            for i, (part_num, post, title) in enumerate(parts):
                safe = self._safe_filename(title)

                # Build nav block
                nav_lines = ['', '---', '', '**Series Navigation**', '']
                if i > 0:
                    prev_safe = self._safe_filename(parts[i - 1][2])
                    nav_lines.append(f'- ← Previous: [[{prev_safe}]]')
                if i < len(parts) - 1:
                    next_safe = self._safe_filename(parts[i + 1][2])
                    nav_lines.append(f'- → Next: [[{next_safe}]]')
                nav_lines.append('')
                nav_block = '\n'.join(nav_lines)

                patched = 0
                for d in dirs_to_check:
                    filepath = d / f"{safe}.md"
                    if not filepath.exists():
                        continue
                    text = filepath.read_text(encoding='utf-8')
                    # Strip any previous nav block
                    marker = '\n---\n\n**Series Navigation**'
                    if marker in text:
                        text = text[:text.index(marker)]
                    filepath.write_text(text.rstrip() + nav_block, encoding='utf-8')
                    print(f"  Part {part_num}: [[{safe}]]  ✓")
                    patched += 1
                    total_linked += 1

                if patched == 0:
                    print(f"  Part {part_num}: file not found — {safe}.md")

        series_count = len(multi)
        print(f"\nDone. Linked {total_linked} files across {series_count} series.")

    def show_config(self):
        """Display current configuration"""
        print(f"Config file: {self.config.config_file}")
        print(f"Local config: {self.config.local_config_file}")
        print()
        print(f"staging_dir:   {self.config.staging_dir}")
        print(f"obsidian_vault: {self.config.obsidian_vault or '(not set)'}")
        print(f"database:      {self.config.database_path}")
        print(f"delay:         {self.config.delay}")
        print(f"max_retries:   {self.config.max_retries}")
        print(f"max_workers:   {self.config.max_workers}")
        sid = self.config.sid
        uid = self.config.uid
        if sid and uid:
            print(f"sid:           {sid[:8]}...{sid[-4:]} (set)")
            print(f"uid:           {uid} (set)")
            print(f"auth:          authenticated (full member-only content)")
        elif sid or uid:
            print(f"sid:           {'(set)' if sid else '(not set)'}")
            print(f"uid:           {'(set)' if uid else '(not set)'}")
            print(f"auth:          incomplete (need both sid and uid)")
        else:
            print(f"sid:           (not set)")
            print(f"uid:           (not set)")
            print(f"auth:          none (member-only posts will be previews only)")
        users = self.config.users
        if users:
            print(f"users:         {', '.join('@' + u for u in users)}")
        else:
            print(f"users:         (none)")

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
        print(f"Set medium.{key} = {value}")
