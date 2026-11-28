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
from scraper.sources.snowflake.config import Config
from scraper.sources.snowflake.db import SnowflakeDatabase
from scraper.sources.snowflake.client import SnowflakeScraper


class SnowflakeManager:
    """Orchestrates Snowflake blog scraping operations"""

    def __init__(self, config=None):
        self.config = config or Config()
        self.config.load()
        self.db = SnowflakeDatabase(self.config.database_path)
        self.scraper = SnowflakeScraper()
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

    def discover(self):
        """Fetch sitemaps and add new post URLs to database"""
        print("Fetching Snowflake blog sitemap...")
        urls = self.scraper.fetch_sitemap_urls()

        new_count = 0
        with self.db:
            if urls:
                print(f"Found {len(urls)} blog URLs in sitemap")
                for entry in urls:
                    added = self.db.add_post(entry['slug'], entry['url'])
                    if added:
                        new_count += 1
            else:
                print("No blog URLs found in sitemap.")

        print(f"New posts added: {new_count}")

        with self.db:
            counts = self.db.get_counts()
        print(f"Total in database: {counts.get('total', 0)}")
        print(f"  Pending:    {counts.get('pending', 0)}")
        print(f"  Downloaded: {counts.get('downloaded', 0)}")
        print(f"  Failed:     {counts.get('failed', 0)}")

    def scrape(self, slug=None, limit=None, parallel=False):
        """Download blog posts"""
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
        """Download posts one at a time"""
        print(f"Scraping {len(posts)} posts (sequential)")
        print(f"Delay between requests: {self.config.delay}s")
        print()

        successful = 0
        failed = 0

        bar = progress(len(posts), "Scraping", "post")
        for i, post in enumerate(posts):
            if self._shutdown:
                say("\nStopping due to shutdown request.")
                break

            prefix = f"[{i+1}/{len(posts)}] {post['slug']}..."

            result = self.scraper.scrape_post(post['url'], retries=self.config.max_retries)

            if result and result['content'] and len(result['content']) >= 100:
                filepath = self._save_post(post['slug'], post['url'], result)
                word_count = len(result['content'].split())
                char_count = len(result['content'])
                author_str = ', '.join(result['authors']) if result['authors'] else None

                with self.db:
                    self.db.update_post(
                        post['slug'],
                        title=result['title'],
                        author=author_str,
                        publish_date=result['date'],
                        categories=result['categories'],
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
                    self.db.update_post(post['slug'], status='failed')
                report(bar, f"{prefix} FAILED (no content)", ok=False)
                failed += 1

            if i < len(posts) - 1 and not self._shutdown:
                time.sleep(self.config.delay)

        bar.close()

        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(0, 0, successful, failed, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _scrape_parallel(self, posts):
        """Download posts in parallel using ThreadPoolExecutor"""
        max_workers = self.config.max_workers
        delay = self.config.delay

        print(f"Scraping {len(posts)} posts (parallel, {max_workers} workers)")
        print(f"Delay between requests: {delay}s per worker")
        print()

        successful = 0
        failed = 0
        counter_lock = threading.Lock()
        completed = 0

        def _fetch_post(post):
            nonlocal completed

            if self._shutdown:
                return None

            result = self.scraper.scrape_post(post['url'], retries=self.config.max_retries)

            with counter_lock:
                completed += 1
                idx = completed

            if result and result['content'] and len(result['content']) >= 100:
                filepath = self._save_post(post['slug'], post['url'], result)
                word_count = len(result['content'].split())
                char_count = len(result['content'])

                report(bar, f"[{idx}/{len(posts)}] {post['slug']}... OK ({word_count} words)")

                time.sleep(delay)
                return {
                    'slug': post['slug'],
                    'success': True,
                    'result': result,
                    'filepath': filepath,
                    'word_count': word_count,
                    'char_count': char_count,
                }
            else:
                report(bar, f"[{idx}/{len(posts)}] {post['slug']}... FAILED (no content)", ok=False)
                time.sleep(delay)
                return {'slug': post['slug'], 'success': False}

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
                    r = outcome['result']
                    author_str = ', '.join(r['authors']) if r['authors'] else None
                    with self.db:
                        self.db.update_post(
                            outcome['slug'],
                            title=r['title'],
                            author=author_str,
                            publish_date=r['date'],
                            categories=r['categories'],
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

        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(0, 0, successful, failed, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _save_post(self, slug, url, result):
        """Save a blog post as Obsidian markdown in clipping format"""
        output_dir = Path(self.config.staging_dir) / 'Snowflake'
        output_dir.mkdir(parents=True, exist_ok=True)

        title = result['title'] or slug
        safe_title = safe_filename(title)
        safe_title = re.sub(r'\s+', ' ', safe_title).strip()
        filepath = output_dir / f"{safe_title}.md"

        yaml_title = title.replace('"', '\\"')
        date = result.get('date') or ''
        today = datetime.now().strftime('%Y-%m-%d')
        description = (result.get('description') or '').replace('"', '\\"')

        fm = ['---']
        fm.append(f'title: "{yaml_title}"')
        fm.append(f'source: "{url}"')

        if result['authors']:
            fm.append('author:')
            for name in result['authors']:
                fm.append(f'  - "[[{name}]]"')

        if date:
            fm.append(f'published: {date}')
        fm.append(f'created: {today}')
        if description:
            fm.append(f'description: "{description}"')
        fm.append('tags:')
        fm.append('  - "clippings"')
        fm.append('  - "snowflake"')
        fm.append('---')

        body_parts = ['\n'.join(fm), '', result['content'], '']

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(body_parts))

        return stored_path(filepath)

    def list_posts(self, status=None, json_output=False):
        """List blog posts"""
        with self.db:
            posts = self.db.get_posts(status=status)

        if json_output:
            print(json.dumps(posts, indent=2, default=str))
            return posts

        if not posts:
            print(f"No posts found{f' with status={status}' if status else ''}.")
            return []

        print(f"\n{'ID':<6} {'Status':<12} {'Date':<12} {'Slug':<50} {'Title'}")
        print('-' * 120)
        for p in posts:
            title = (p.get('title') or '')[:40]
            date = str(p.get('publish_date') or '')[:10]
            print(f"{p['id']:<6} {p['status']:<12} {date:<12} {p['slug'][:49]:<50} {title}")
        print(f"\nTotal: {len(posts)}")
        return posts

    def show_status(self):
        """Show summary statistics"""
        with self.db:
            counts = self.db.get_counts()

        total = counts.get('total', 0)
        pending = counts.get('pending', 0)
        downloaded = counts.get('downloaded', 0)
        failed = counts.get('failed', 0)

        print(f"\nSnowflake Blog Scraper Status")
        print(f"{'='*40}")
        print(f"Total:          {total}")
        print(f"  Pending:      {pending}")
        print(f"  Downloaded:   {downloaded}")
        print(f"  Failed:       {failed}")

        if total > 0:
            pct = (downloaded / total) * 100
            print(f"\nProgress: {pct:.1f}%")
        print()

    def move_to_obsidian(self, all_posts=False):
        """Move downloaded posts to Obsidian vault (existing vault files are never overwritten)"""
        obsidian_path = require_vault(self.config.obsidian_vault,
                                      "scraper snowflake config set obsidian_vault /path/to/vault")
        if not obsidian_path:
            return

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
                outcome = copy_into_vault(src_file, obsidian_path / 'Snowflake' / src_file.name)
                kept += outcome == KEPT_EXISTING
                moved_slugs.append(post['slug'])

        with self.db:
            self.db.mark_moved(moved_slugs)

        print(f"Moved {len(moved_slugs)} posts to: {obsidian_path}{kept_note(kept)}")

    def retry_failed(self):
        """Reset failed posts to pending"""
        with self.db:
            count = self.db.reset_failed()
        print(f"Reset failed posts. Pending count: {count}")

    def show_config(self):
        """Display current configuration"""
        print(f"Config file: {self.config.config_file}")
        print(f"Local config: {self.config.local_config_file}")
        print()
        print(f"staging_dir:   {self.config.staging_dir}")
        print(f"obsidian_vault:{self.config.obsidian_vault or '(not set)'}")
        print(f"database:      {self.config.database_path}")
        print(f"delay:         {self.config.delay}")
        print(f"max_retries:   {self.config.max_retries}")
        print(f"max_workers:   {self.config.max_workers}")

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
        print(f"Set snowflake.{key} = {value}")
