import re
import sys
import json
import time
import signal
import threading
from pathlib import Path
from scraper.core.obsidian import KEPT_EXISTING, copy_into_vault, kept_note, require_vault
from scraper.paths import resolve_path, stored_path
from scraper.core.progress import progress, report, say
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from scraper.sources.docs.config import Config
from scraper.sources.docs.db import DocsDatabase
from scraper.sources.docs.base import SITE_SCRAPERS


class DocsManager:
    """Orchestrates documentation scraping operations"""

    def __init__(self, config=None):
        self.config = config or Config()
        self.config.load()
        self.db = DocsDatabase(self.config.database_path)
        self._shutdown = False

    def _get_scrapers(self, site=None):
        """Get scraper instances, optionally filtered by site key"""
        if site:
            if site not in SITE_SCRAPERS:
                print(f"Error: Unknown site '{site}'")
                print(f"Available sites: {', '.join(SITE_SCRAPERS.keys())}")
                return {}
            return {site: SITE_SCRAPERS[site]()}
        return {key: cls() for key, cls in SITE_SCRAPERS.items()}

    def _setup_signal_handlers(self):
        """Setup graceful shutdown on Ctrl+C"""
        def handler(signum, frame):
            if self._shutdown:
                say("\nForce quit.")
                sys.exit(1)
            say("\nShutting down gracefully (press Ctrl+C again to force)...")
            self._shutdown = True
        signal.signal(signal.SIGINT, handler)

    def discover(self, site=None):
        """Discover documentation pages from configured sites"""
        scrapers = self._get_scrapers(site)
        if not scrapers:
            return

        with self.db:
            for site_key, scraper in scrapers.items():
                pages = scraper.discover_pages()
                if not pages:
                    print(f"No pages discovered for {scraper.SITE_LABEL}")
                    continue

                new_count = 0
                for page in pages:
                    added = self.db.add_page(
                        site=site_key,
                        slug=page['slug'],
                        url=page['url'],
                        title=page.get('title'),
                        parent_path=page.get('parent_path', ''),
                    )
                    if added:
                        new_count += 1

                counts = self.db.get_counts(site=site_key)
                self.db.add_sync_log(site_key, len(pages), new_count, 0, 0, 'discovered')

                print(f"\n{scraper.SITE_LABEL}: {new_count} new pages added (of {len(pages)} discovered)")
                print(f"  Total in database: {counts.get('total', 0)}")
                print(f"  Pending: {counts.get('pending', 0)}")
                print(f"  Downloaded: {counts.get('downloaded', 0)}")
                print(f"  Failed: {counts.get('failed', 0)}")

    def scrape(self, site=None, limit=None, slug=None, parallel=False, slug_prefix=None):
        """Scrape documentation pages"""
        self._setup_signal_handlers()

        scrapers = self._get_scrapers(site)
        if not scrapers:
            return

        with self.db:
            for site_key, scraper in scrapers.items():
                if self._shutdown:
                    break

                pages = self.db.get_pages(site=site_key, status='pending', limit=limit,
                                          slug=slug, slug_prefix=slug_prefix)

                if not pages:
                    print(f"No pending pages for {scraper.SITE_LABEL}.")
                    continue

                if parallel and not slug:
                    self._scrape_parallel(pages, scraper, site_key)
                else:
                    self._scrape_sequential(pages, scraper, site_key)

    def _scrape_sequential(self, pages, scraper, site_key):
        """Scrape pages one at a time"""
        print(f"\nScraping {len(pages)} {scraper.SITE_LABEL} pages (sequential)")
        print(f"Delay between requests: {self.config.delay}s")
        print()

        successful = 0
        failed = 0

        bar = progress(len(pages), "Scraping", "page")
        for i, page in enumerate(pages):
            if self._shutdown:
                say("\nStopping due to shutdown request.")
                break

            title_display = (page.get('title') or page['slug'])[:60]
            prefix = f"[{i+1}/{len(pages)}] {title_display}..."

            result = scraper.fetch_page_content(
                page['url'], page['slug'], retries=self.config.max_retries
            )

            if result and not result.get('error') and result.get('content'):
                filepath = self._save_page(page, result, scraper)

                word_count = len(result['content'].split())
                char_count = len(result['content'])

                self.db.update_page(
                    site_key, page['slug'],
                    title=result.get('title') or page.get('title'),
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
                self.db.update_page(
                    site_key, page['slug'],
                    status='failed',
                    error_reason=error_reason,
                    error_detail=error_detail,
                )
                report(bar, f"{prefix} FAILED ({error_reason})", ok=False)
                failed += 1

            if i < len(pages) - 1 and not self._shutdown:
                time.sleep(self.config.delay)

        bar.close()

        self.db.add_sync_log(site_key, 0, 0, successful, failed,
                             'success' if failed == 0 else 'partial')
        print(f"\n{scraper.SITE_LABEL}: {successful} downloaded, {failed} failed")

    def _scrape_parallel(self, pages, scraper, site_key):
        """Scrape pages in parallel using ThreadPoolExecutor"""
        max_workers = self.config.max_workers
        delay = self.config.delay

        print(f"\nScraping {len(pages)} {scraper.SITE_LABEL} pages (parallel, {max_workers} workers)")
        print(f"Delay between requests: {delay}s per worker")
        print()

        successful = 0
        failed = 0
        counter_lock = threading.Lock()
        completed = 0

        def _fetch_page(page):
            nonlocal completed

            if self._shutdown:
                return None

            result = scraper.fetch_page_content(
                page['url'], page['slug'], retries=self.config.max_retries
            )

            with counter_lock:
                completed += 1
                idx = completed

            title_display = (page.get('title') or page['slug'])[:60]

            if result and not result.get('error') and result.get('content'):
                filepath = self._save_page(page, result, scraper)
                word_count = len(result['content'].split())
                char_count = len(result['content'])

                report(bar, f"[{idx}/{len(pages)}] {title_display}... OK ({word_count} words)")

                time.sleep(delay)
                return {
                    'site': site_key,
                    'slug': page['slug'],
                    'success': True,
                    'result': result,
                    'title': page.get('title'),
                    'filepath': filepath,
                    'word_count': word_count,
                    'char_count': char_count,
                }
            else:
                error_reason = result.get('reason', 'unknown') if result else 'unknown'
                report(bar, f"[{idx}/{len(pages)}] {title_display}... FAILED ({error_reason})", ok=False)

                time.sleep(delay)
                return {
                    'site': site_key,
                    'slug': page['slug'],
                    'success': False,
                    'error_reason': error_reason,
                    'error_detail': result.get('detail', '') if result else '',
                }

        bar = progress(len(pages), "Scraping", "page")
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for page in pages:
                if self._shutdown:
                    break
                future = executor.submit(_fetch_page, page)
                futures[future] = page

            for future in as_completed(futures):
                if self._shutdown:
                    executor.shutdown(wait=False, cancel_futures=True)
                    break

                outcome = future.result()
                if outcome is None:
                    continue

                if outcome['success']:
                    r = outcome['result']
                    self.db.update_page(
                        outcome['site'], outcome['slug'],
                        title=r.get('title') or outcome.get('title'),
                        word_count=outcome['word_count'],
                        char_count=outcome['char_count'],
                        file_path=outcome['filepath'],
                        status='downloaded',
                        downloaded_at=datetime.now(),
                    )
                    successful += 1
                else:
                    self.db.update_page(
                        outcome['site'], outcome['slug'],
                        status='failed',
                        error_reason=outcome.get('error_reason', 'unknown'),
                        error_detail=outcome.get('error_detail', ''),
                    )
                    failed += 1

        bar.close()

        self.db.add_sync_log(site_key, 0, 0, successful, failed,
                             'success' if failed == 0 else 'partial')
        print(f"\n{scraper.SITE_LABEL}: {successful} downloaded, {failed} failed")

    def _save_page(self, page, result, scraper):
        """Save a documentation page as Obsidian markdown"""
        slug = page['slug']

        # Build file path mirroring URL hierarchy
        # e.g. docs_obsidian/Snowflake/guides/data-loading.md
        site_dir = Path(self.config.staging_dir) / scraper.SITE_LABEL

        # Use scraper-specific path parts (allows stripping language prefixes etc.)
        slug_parts = scraper.slug_to_file_parts(slug)
        if len(slug_parts) > 1:
            subdir = '/'.join(slug_parts[:-1])
            filename = slug_parts[-1]
        else:
            subdir = ''
            filename = slug

        # Clean filename
        safe_filename = re.sub(r'[<>:"|?*]', '', filename)
        safe_filename = re.sub(r'\s+', ' ', safe_filename).strip()
        if not safe_filename:
            safe_filename = 'index'

        if subdir:
            output_dir = site_dir / subdir
        else:
            output_dir = site_dir

        output_dir.mkdir(parents=True, exist_ok=True)
        filepath = output_dir / f"{safe_filename}.md"

        # Build frontmatter
        title = result.get('title') or page.get('title') or slug
        yaml_title = title.replace('"', '\\"')
        url = page.get('url', '')
        today = datetime.now().strftime('%Y-%m-%d')

        tags = scraper.base_tags(page) + scraper.extra_tags(page)

        fm = []
        fm.append('---')
        fm.append(f'title: "{yaml_title}"')
        fm.append(f'source: "{url}"')
        fm.append(f'created: {today}')
        fm.append('tags:')
        for tag in tags:
            fm.append(f'  - "{tag}"')
        fm.append('---')

        body_parts = ['\n'.join(fm)]
        body_parts.append('')
        body_parts.append(result['content'])
        body_parts.append('')

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write('\n'.join(body_parts))

        return stored_path(filepath)

    def list_pages(self, site=None, status=None, json_output=False):
        """List documentation pages"""
        with self.db:
            pages = self.db.get_pages(site=site, status=status)

        if json_output:
            print(json.dumps(pages, indent=2, default=str))
            return pages

        if not pages:
            filters = []
            if site:
                filters.append(f'site={site}')
            if status:
                filters.append(f'status={status}')
            filter_str = f" ({', '.join(filters)})" if filters else ''
            print(f"No pages found{filter_str}.")
            return []

        print(f"\n{'ID':<6} {'Site':<12} {'Status':<12} {'Slug'}")
        print('-' * 90)
        for p in pages:
            slug_display = (p.get('slug') or '')[:55]
            print(f"{p['id']:<6} {p['site']:<12} {p['status']:<12} {slug_display}")
        print(f"\nTotal: {len(pages)}")
        return pages

    def show_status(self, site=None):
        """Show summary statistics"""
        scrapers = self._get_scrapers(site)
        sites_to_show = list(scrapers.keys()) if scrapers else list(SITE_SCRAPERS.keys())

        with self.db:
            print(f"\nDocumentation Scraper Status")
            print(f"{'='*50}")

            for site_key in sites_to_show:
                counts = self.db.get_counts(site=site_key)
                label = SITE_SCRAPERS[site_key].SITE_LABEL if site_key in SITE_SCRAPERS else site_key
                total = counts.get('total', 0)
                pending = counts.get('pending', 0)
                downloaded = counts.get('downloaded', 0)
                failed = counts.get('failed', 0)

                print(f"\n{label}:")
                print(f"  Total pages:   {total}")
                print(f"  Pending:       {pending}")
                print(f"  Downloaded:    {downloaded}")
                print(f"  Failed:        {failed}")

                if total > 0:
                    pct = (downloaded / total) * 100
                    print(f"  Progress:      {pct:.1f}%")

            # Overall totals
            all_counts = self.db.get_counts()
            total = all_counts.get('total', 0)
            if total > 0 and len(sites_to_show) > 1:
                print(f"\nOverall: {all_counts.get('downloaded', 0)}/{total} downloaded "
                      f"({all_counts.get('downloaded', 0)/total*100:.1f}%)")
            print()

    def move_to_obsidian(self, all_pages=False, site=None):
        """Move downloaded pages to Obsidian vault (existing vault files are never overwritten)"""
        obsidian_path = require_vault(self.config.obsidian_vault,
                                      "scraper docs config set obsidian_vault /path/to/vault")
        if not obsidian_path:
            return

        with self.db:
            pages = self.db.get_unmoved_pages(site=site)

            if not pages:
                print("No pages to move (all already in Obsidian or none downloaded).")
                return

            moved_count = 0
            kept = 0
            for page in pages:
                src_file = Path(resolve_path(page['file_path']))
                if not src_file.exists():
                    continue

                # Preserve directory structure relative to staging_dir
                try:
                    rel_path = src_file.relative_to(self.config.staging_dir)
                except ValueError:
                    rel_path = Path(page['site'].capitalize()) / src_file.name

                outcome = copy_into_vault(src_file, obsidian_path / rel_path)
                kept += outcome == KEPT_EXISTING
                moved_count += 1

            # Mark all as moved
            for site_key in set(p['site'] for p in pages):
                site_slugs = [p['slug'] for p in pages if p['site'] == site_key]
                self.db.mark_moved(site_key, site_slugs)

        print(f"Moved {moved_count} pages to: {obsidian_path}{kept_note(kept)}")

    def retry_failed(self, site=None, force=False):
        """Reset failed (or all downloaded) pages to pending"""
        with self.db:
            count = self.db.reset_failed(site=site, force=force)
        label = "all downloaded+failed" if force else "failed"
        print(f"Reset {label} pages to pending. Pending count: {count}")

    def show_config(self):
        """Display current configuration"""
        print(f"Config file: {self.config.config_file}")
        print(f"Local config: {self.config.local_config_file}")
        print()
        print(f"staging_dir:     {self.config.staging_dir}")
        print(f"obsidian_vault:  {self.config.obsidian_vault or '(not set)'}")
        print(f"database:        {self.config.database_path}")
        print(f"delay:           {self.config.delay}")
        print(f"max_retries:     {self.config.max_retries}")
        print(f"max_workers:     {self.config.max_workers}")
        print()
        print(f"Available sites: {', '.join(SITE_SCRAPERS.keys())}")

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
        print(f"Set docs.{key} = {value}")
