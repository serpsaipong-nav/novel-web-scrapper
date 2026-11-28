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
from scraper.sources.blogs.db import BlogDatabase
from scraper.sources.blogs.config import Config
from scraper.sources.blogs.client import DatabricksBlogScraper


class BlogManager:
    """Orchestrates blog scraping operations"""

    def __init__(self, config=None):
        self.config = config or Config()
        self.config.load()
        self.db = BlogDatabase(self.config.database_path)
        self.scraper = DatabricksBlogScraper()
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
        """Fetch sitemaps and add new blog + glossary URLs to database"""
        # Discover blog posts
        print("Fetching Databricks blog sitemap...")
        blog_urls = self.scraper.fetch_sitemap_urls()

        blog_new = 0
        with self.db:
            if blog_urls:
                print(f"Found {len(blog_urls)} blog URLs in sitemap")
                for entry in blog_urls:
                    added = self.db.add_post(entry['slug'], entry['url'], content_type='blog')
                    if added:
                        blog_new += 1
            else:
                print("No blog URLs found in sitemap.")

        print(f"New blog posts added: {blog_new}")

        # Discover glossary pages
        print()
        print("Fetching Databricks glossary sitemap...")
        glossary_urls = self.scraper.fetch_glossary_urls()

        glossary_new = 0
        with self.db:
            if glossary_urls:
                print(f"Found {len(glossary_urls)} glossary URLs in sitemap")
                for entry in glossary_urls:
                    added = self.db.add_post(entry['slug'], entry['url'], content_type='glossary')
                    if added:
                        glossary_new += 1
            else:
                print("No glossary URLs found in sitemap.")

        print(f"New glossary pages added: {glossary_new}")

        # Summary
        print()
        with self.db:
            blog_counts = self.db.get_counts(content_type='blog')
            glossary_counts = self.db.get_counts(content_type='glossary')
            total_counts = self.db.get_counts()

        print(f"Total in database: {total_counts.get('total', 0)}")
        print(f"  Blog:     {blog_counts.get('total', 0)} (pending: {blog_counts.get('pending', 0)})")
        print(f"  Glossary: {glossary_counts.get('total', 0)} (pending: {glossary_counts.get('pending', 0)})")

    def scrape(self, slug=None, limit=None, parallel=False):
        """Download blog posts via Gatsby page-data JSON"""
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

    def _scrape_one(self, post):
        """Fetch a single post/glossary page based on content_type."""
        content_type = post.get('content_type', 'blog')
        if content_type == 'glossary':
            return self.scraper.scrape_glossary(post['slug'], retries=self.config.max_retries)
        return self.scraper.scrape_post(post['url'], retries=self.config.max_retries)

    def _scrape_sequential(self, posts):
        """Download posts one at a time"""
        print(f"Scraping {len(posts)} blog posts (sequential)")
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

            result = self._scrape_one(post)

            if result and result['content'] and len(result['content']) >= 100:
                ct = post.get('content_type', 'blog')
                filepath = self._save_post(post['slug'], post['url'], result, content_type=ct)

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

        # Log sync
        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(0, 0, successful, failed, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _scrape_parallel(self, posts):
        """Download posts in parallel using ThreadPoolExecutor.

        HTTP fetching and file saving run in parallel threads.
        DB writes are serialized on the main thread to avoid DuckDB
        concurrency issues.
        """
        max_workers = self.config.max_workers
        delay = self.config.delay

        print(f"Scraping {len(posts)} blog posts (parallel, {max_workers} workers)")
        print(f"Delay between requests: {delay}s per worker")
        print()

        successful = 0
        failed = 0
        counter_lock = threading.Lock()
        completed = 0

        def _fetch_post(post):
            """Fetch and save post content (no DB writes)."""
            nonlocal completed

            if self._shutdown:
                return None

            result = self._scrape_one(post)

            with counter_lock:
                completed += 1
                idx = completed

            if result and result['content'] and len(result['content']) >= 100:
                ct = post.get('content_type', 'blog')
                filepath = self._save_post(post['slug'], post['url'], result, content_type=ct)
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
                return {
                    'slug': post['slug'],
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

        # Log sync
        with self.db:
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(0, 0, successful, failed, status)

        print(f"\nComplete: {successful} downloaded, {failed} failed")

    def _save_post(self, slug, url, result, content_type='blog'):
        """Save a blog post or glossary page as Obsidian markdown matching clipping format.

        Format matches existing Obsidian clippings with:
        - Title-based filename
        - Authors as wikilinks in YAML list
        - published/created date fields
        - description from meta tags
        - #### Summary section with AI-generated bullet points
        """
        subfolder = 'Databricks Glossary' if content_type == 'glossary' else 'Databricks'
        output_dir = Path(self.config.staging_dir) / subfolder
        output_dir.mkdir(parents=True, exist_ok=True)

        # Filename based on title (sanitized)
        title = result['title'] or slug
        safe_title = safe_filename(title)
        safe_title = re.sub(r'\s+', ' ', safe_title).strip()
        filepath = output_dir / f"{safe_title}.md"

        # Escape quotes in title for YAML
        yaml_title = title.replace('"', '\\"')

        date = result['date'] or ''
        today = datetime.now().strftime('%Y-%m-%d')
        description = (result.get('description') or '').replace('"', '\\"')

        # Build frontmatter
        fm = []
        fm.append('---')
        fm.append(f'title: "{yaml_title}"')
        fm.append(f'source: "{url}"')

        # Authors as wikilinks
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
        fm.append('  - "databricks"')
        if content_type == 'glossary':
            fm.append('  - "glossary"')
        fm.append('---')

        # Build body
        body_parts = ['\n'.join(fm)]

        # Summary section
        summary = result.get('summary', '')
        if summary:
            body_parts.append('#### Summary')
            body_parts.append('')
            body_parts.append(summary)

        # Main content
        body_parts.append('')
        body_parts.append(result['content'])
        body_parts.append('')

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
            blog_counts = self.db.get_counts(content_type='blog')
            glossary_counts = self.db.get_counts(content_type='glossary')

        total = counts.get('total', 0)
        pending = counts.get('pending', 0)
        downloaded = counts.get('downloaded', 0)
        failed = counts.get('failed', 0)

        print(f"\nDatabricks Blog Scraper Status")
        print(f"{'='*40}")
        print(f"Total:          {total}")
        print(f"  Pending:      {pending}")
        print(f"  Downloaded:   {downloaded}")
        print(f"  Failed:       {failed}")

        if total > 0:
            pct = (downloaded / total) * 100
            print(f"\nProgress: {pct:.1f}%")

        # Per-type breakdown
        bt = blog_counts.get('total', 0)
        gt = glossary_counts.get('total', 0)
        if bt or gt:
            print(f"\nBy type:")
            if bt:
                print(f"  Blog:     {bt} total, {blog_counts.get('downloaded', 0)} downloaded, "
                      f"{blog_counts.get('pending', 0)} pending, {blog_counts.get('failed', 0)} failed")
            if gt:
                print(f"  Glossary: {gt} total, {glossary_counts.get('downloaded', 0)} downloaded, "
                      f"{glossary_counts.get('pending', 0)} pending, {glossary_counts.get('failed', 0)} failed")

        print()

    def move_to_obsidian(self, all_posts=False):
        """Move downloaded posts to Obsidian vault (existing vault files are never overwritten)"""
        obsidian_path = require_vault(self.config.obsidian_vault,
                                      "scraper blogs config set obsidian_vault /path/to/vault")
        if not obsidian_path:
            return

        with self.db:
            posts = self.db.get_unmoved_posts()

        if not posts:
            print("No posts to move (all already in Obsidian or none downloaded).")
            return

        moved_slugs = []
        blog_count = 0
        glossary_count = 0
        kept = 0
        for post in posts:
            src_file = Path(resolve_path(post['file_path']))
            if src_file.exists():
                ct = post.get('content_type', 'blog')
                subfolder = 'Databricks Glossary' if ct == 'glossary' else 'Databricks'
                outcome = copy_into_vault(src_file, obsidian_path / subfolder / src_file.name)
                kept += outcome == KEPT_EXISTING
                moved_slugs.append(post['slug'])
                if ct == 'glossary':
                    glossary_count += 1
                else:
                    blog_count += 1

        with self.db:
            self.db.mark_moved(moved_slugs)

        parts = []
        if blog_count:
            parts.append(f"{blog_count} blog posts")
        if glossary_count:
            parts.append(f"{glossary_count} glossary pages")
        print(f"Moved {' + '.join(parts) if parts else '0 posts'} to: {obsidian_path}{kept_note(kept)}")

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
        print(f"Set blogs.{key} = {value}")
