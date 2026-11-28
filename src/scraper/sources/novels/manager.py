import re
import json
import shutil
import threading
from urllib.parse import urlparse
from pathlib import Path
from scraper.core.progress import progress, report, say
from scraper.paths import resolve_path, stored_path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
import duckdb
from scraper.sources.novels.config import Config
from scraper.sources.novels.db import Database
from scraper.sources.novels.base import NovelScraper
from scraper.sources.novels.registry import extract_slug_from_url, get_scraper_for_url


class NovelManager:
    """Main manager for novel scraping operations"""

    def __init__(self, config: Config = None):
        self.config = config or Config()
        self.config.load()
        self.db = Database(self.config.database_path)

    def add_novel(self, url, name):
        """Add a new novel to track"""
        scraper, site = get_scraper_for_url(url, self.config)
        if not scraper:
            print(f"Error: Unsupported site for URL: {url}")
            return None

        slug = extract_slug_from_url(url, site)
        if not slug:
            print(f"Error: Could not extract novel slug from URL")
            return None

        with self.db:
            novel_id = self.db.add_novel(name, slug, url, site)
            print(f"Added novel: {name} (ID: {novel_id})")
            return novel_id

    def list_novels(self, json_output=False):
        """List all tracked novels"""
        with self.db:
            novels = self.db.list_novels()

        if json_output:
            print(json.dumps(novels, indent=2, default=str))
            return novels

        if not novels:
            print("No novels being tracked. Use 'add' to add a novel.")
            return []

        print(f"\n{'ID':<4} {'Name':<35} {'Status':<10} {'Chapters':<10} {'Site'}")
        print("-" * 80)
        for n in novels:
            print(f"{n['id']:<4} {n['name'][:34]:<35} {n['status']:<10} {n['latest_chapter']:<10} {n['site']}")
        print()
        return novels

    def remove_novel(self, name):
        """Remove a novel from tracking"""
        with self.db:
            novel = self.db.get_novel(name=name)
            if not novel:
                print(f"Error: Novel '{name}' not found")
                return False

            self.db.remove_novel(novel['id'])
            print(f"Removed novel: {name}")
            return True

    def check_novels(self, name=None, json_output=False):
        """Check for new chapters"""
        with self.db:
            if name:
                novel = self.db.get_novel(name=name)
                if not novel:
                    print(f"Error: Novel '{name}' not found")
                    return []
                novels = [novel]
            else:
                novels = self.db.list_novels()

        results = []
        for novel in novels:
            if self.config.is_paused(novel['url']):
                print(f"Skipping {novel['name']}: site is in paused_sites")
                continue
            scraper, _ = get_scraper_for_url(novel['url'], self.config)
            if not scraper:
                continue

            print(f"Checking: {novel['name']}...", end=" ", flush=True)

            chapters = scraper.get_chapter_list(novel['slug'])
            latest_available = max(c['num'] for c in chapters) if chapters else 0

            with self.db:
                latest_local = self.db.get_latest_chapter(novel['id'])

            new_count = max(0, latest_available - latest_local)
            status = scraper.get_novel_status(novel['slug'])

            # An empty chapter list means the fetch failed (dead domain, changed URL
            # scheme, soft 404). Without this it subtracts to new_count == 0 and reads
            # as "up to date", so a broken scraper looks like a novel with no updates.
            fetch_failed = not chapters

            result = {
                'name': novel['name'],
                'local': latest_local,
                'available': latest_available,
                'new': new_count,
                'status': status,
                'error': fetch_failed,
            }
            results.append(result)

            if fetch_failed:
                print(f"FETCH FAILED (have {latest_local} local, site returned no chapters)")
            elif new_count > 0:
                print(f"{latest_local} local, {latest_available} available (+{new_count} new) [{status}]")
            else:
                print(f"up to date ({latest_local}) [{status}]")

            # Update last checked
            with self.db:
                self.db.update_novel(novel['id'], last_checked_at=datetime.now(), status=status)
                if status == 'completed':
                    self.db.update_novel(novel['id'], completed_at=datetime.now(),
                                         total_chapters=latest_available)

        if json_output:
            print(json.dumps(results, indent=2))

        return results

    def sync_novel(self, name=None, all_novels=False, parallel=True):
        """Download new chapters"""
        with self.db:
            if all_novels:
                novels = self.db.list_novels()
            elif name:
                novel = self.db.get_novel(name=name)
                if not novel:
                    print(f"Error: Novel '{name}' not found")
                    return
                novels = [novel]
            else:
                print("Error: Specify --name or --all")
                return

        # Novels on different sites run concurrently; each site is paced by its RateLimiter
        by_site = {}
        for novel in novels:
            by_site.setdefault(novel['site'], []).append(novel)

        results = []
        results_lock = threading.Lock()

        bar = progress(len(novels), "Checking novels", "novel")

        def sync_site(site_novels):
            for novel in site_novels:
                try:
                    outcome = self._sync_single_novel(novel, parallel)
                except Exception as e:
                    say(f"Error syncing {novel['name']}: {e}")
                    outcome = 'error'
                with results_lock:
                    results.append((novel['name'], outcome))
                    bar.update(1)

        with bar, ThreadPoolExecutor(max_workers=len(by_site) or 1) as executor:
            list(executor.map(sync_site, by_site.values()))

        with self.db:
            self.db.conn.execute("CHECKPOINT")

        return self._print_sync_summary(results)

    # Per-novel outcomes of _sync_single_novel. PROBLEM outcomes mean we could not tell
    # whether the novel is up to date, or some chapters failed; they must never look like "no new".
    PROBLEM_OUTCOMES = {
        'fetch_failed': 'chapter list could not be fetched',
        'error': 'unexpected error',
        'partial': 'some chapters failed to download',
    }

    def _print_sync_summary(self, results):
        """Print greppable summary lines (scripts/sync_all.sh reads them) and return the counts."""
        counts = {}
        for _, outcome in results:
            counts[outcome] = counts.get(outcome, 0) + 1
        problems = [(name, outcome) for name, outcome in results if outcome in self.PROBLEM_OUTCOMES]
        skipped = counts.get('skipped', 0)           # novels with no usable URL; not a failure
        paused = counts.get('paused', 0)             # sites deliberately switched off in config; not a failure
        attempted = len(results) - skipped - paused
        print(f"\nSYNC_SUMMARY attempted={attempted} synced={counts.get('synced', 0)} "
              f"no_new={counts.get('no_new', 0)} failed={len(problems)} skipped={skipped} paused={paused}")
        if problems:
            print("SYNC_FAILED " + "; ".join(
                f"{name} ({self.PROBLEM_OUTCOMES[outcome]})" for name, outcome in sorted(problems)))
        return {'attempted': attempted, 'failed': len(problems), 'skipped': skipped, 'paused': paused, 'counts': counts}

    def _sync_single_novel(self, novel, parallel=True):
        """Sync a single novel. Returns its outcome: synced, partial, no_new, fetch_failed, skipped or paused."""
        if self.config.is_paused(novel['url']):
            say(f"Paused (site in paused_sites): {novel['name']}")
            return 'paused'
        scraper, _ = get_scraper_for_url(novel['url'], self.config)
        if not scraper:
            say(f"Error: No scraper for {novel['name']}")
            return 'skipped'

        # Get chapter list
        chapters = scraper.get_chapter_list(novel['slug'])
        if not chapters:
            say(f"{novel['name']}: failed to fetch chapter list")
            return 'fetch_failed'

        # Find chapters not downloaded yet (including gaps left by earlier failures)
        with self.db:
            have = {c['chapter_num'] for c in self.db.get_chapters(novel['id'])}

        # Novels imported mid-series start at their first local chapter; don't backfill below it
        floor = min(have) if have else 0
        new_chapters = [c for c in chapters if c['num'] not in have and c['num'] >= floor]

        if not new_chapters:
            say(f"{novel['name']}: no new chapters")
            return 'no_new'

        say(f"Found {len(new_chapters)} new chapters ({new_chapters[0]['num']} to {new_chapters[-1]['num']}): {novel['name']}")

        # Download
        if parallel and len(new_chapters) > 1:
            downloaded, failed = self._download_parallel(scraper, novel, new_chapters)
        else:
            downloaded, failed = self._download_sequential(scraper, novel, new_chapters)
        successful = len(downloaded)

        # Create index and update navigation (only new chapters + their neighbours)
        if successful > 0:
            with self.db:
                all_chapters = self.db.get_chapters(novel['id'])
                chapter_nums = [c['chapter_num'] for c in all_chapters]
            scraper.create_index_file(novel['name'], chapter_nums)
            scraper.update_chapter_navigation(novel['name'], chapter_nums, only=downloaded)

        # Log sync
        with self.db:
            latest_available = max(c['num'] for c in chapters)
            status = 'success' if failed == 0 else 'partial'
            self.db.add_sync_log(novel['id'], latest_available, len(new_chapters),
                                 successful, status)

        say(f"{novel['name']}: complete, {successful} downloaded, {failed} failed")
        return 'partial' if failed else 'synced'

    DB_BATCH = 50

    # Pages that aren't the chapter: link-out stubs, login/preview walls
    _PLACEHOLDER = re.compile(r'click the link to start reading|log ?in to (read|continue)|read (the )?(full|rest of the) chapter (at|on)', re.I)

    def _looks_like_placeholder(self, content, seen):
        """Reject content that is a stub rather than the chapter. `seen` maps a
        content fingerprint to the first chapter that had it: the same text on
        several chapters means the site served the novel synopsis."""
        if self._PLACEHOLDER.search(content):
            return 'link-out/preview stub'
        key = re.sub(r'\W+', '', content)[:400]
        if key in seen:
            return f'same text as chapter {seen[key]} (site served synopsis)'
        return None

    def _flush_chapters(self, novel, rows):
        if rows:
            with self.db:
                for chapter_num, title, filepath, char_count in rows:
                    self.db.add_chapter(novel['id'], chapter_num, title, stored_path(filepath), char_count)
            rows.clear()

    def _download_parallel(self, scraper, novel, chapters):
        """Download chapters in parallel; request pacing comes from the per-site RateLimiter"""
        max_workers = self.config.max_workers
        rps = self.config.requests_per_second(urlparse(chapters[0]['url']).netloc)
        say(f"{novel['name']}: downloading with {max_workers} workers ({rps} req/s)")

        downloaded, failed, pending = [], 0, []
        seen, seen_lock = {}, threading.Lock()

        def download_chapter(chapter):
            title, content = scraper.scrape_chapter_by_url(chapter['url'])
            if content:
                with seen_lock:
                    reason = self._looks_like_placeholder(content, seen)
                    seen.setdefault(re.sub(r'\W+', '', content)[:400], chapter['num'])
                if reason:
                    say(f"  {novel['name']}: chapter {chapter['num']} rejected: {reason}")
                    return chapter['num'], False, None, None, None
                filepath, char_count = scraper.save_chapter(novel['name'], chapter['num'], title, content)
                return chapter['num'], True, title, filepath, char_count
            return chapter['num'], False, None, None, None

        with progress(len(chapters), novel['name'], "ch", leave=False) as bar, \
                ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(download_chapter, ch) for ch in chapters]

            for i, future in enumerate(as_completed(futures)):
                chapter_num, success, title, filepath, char_count = future.result()

                if success:
                    pending.append((chapter_num, title, filepath, char_count))
                    downloaded.append(chapter_num)
                    report(bar, f"[{i+1}/{len(chapters)}] Chapter {chapter_num}: OK ({char_count} chars)")
                else:
                    failed += 1
                    report(bar, f"[{i+1}/{len(chapters)}] Chapter {chapter_num}: FAILED ({novel['name']})", ok=False)

                if len(pending) >= self.DB_BATCH:
                    self._flush_chapters(novel, pending)

        self._flush_chapters(novel, pending)
        return downloaded, failed

    def _download_sequential(self, scraper, novel, chapters):
        """Download chapters sequentially (paced by the per-site RateLimiter)"""
        seen = {}
        downloaded = []
        failed = 0

        bar = progress(len(chapters), novel['name'], "ch", leave=False)
        for i, chapter in enumerate(chapters):
            prefix = f"[{i+1}/{len(chapters)}] Chapter {chapter['num']}..."

            title, content = scraper.scrape_chapter_by_url(chapter['url'])
            reason = self._looks_like_placeholder(content, seen) if content else None
            if content:
                seen.setdefault(re.sub(r'\W+', '', content)[:400], chapter['num'])
            if reason:
                say(f"  {novel['name']}: chapter {chapter['num']} rejected: {reason}")
                content = None

            if content:
                filepath, char_count = scraper.save_chapter(novel['name'], chapter['num'], title, content)
                with self.db:
                    self.db.add_chapter(novel['id'], chapter['num'], title, stored_path(filepath), char_count)
                report(bar, f"{prefix} OK ({char_count} chars)")
                downloaded.append(chapter['num'])
            else:
                report(bar, f"{prefix} FAILED ({novel['name']})", ok=False)
                failed += 1

        bar.close()
        return downloaded, failed

    def move_to_obsidian(self, name=None, all_novels=False):
        """Move downloaded chapters to Obsidian vault"""
        obsidian_path = self.config.obsidian_vault
        if not obsidian_path:
            print("Error: Obsidian vault path not configured")
            print("Run: scraper novels config set obsidian_vault /path/to/vault")
            return

        obsidian_path = Path(obsidian_path).expanduser()
        if not obsidian_path.exists():
            print(f"Error: Obsidian vault path does not exist: {obsidian_path}")
            return

        with self.db:
            if all_novels:
                novels = self.db.list_novels()
            elif name:
                novel = self.db.get_novel(name=name)
                if not novel:
                    print(f"Error: Novel '{name}' not found")
                    return
                novels = [novel]
            else:
                print("Error: Specify --name or --all")
                return

        for novel in novels:
            self._move_novel_to_obsidian(novel, obsidian_path)

    def _move_novel_to_obsidian(self, novel, obsidian_path):
        """Move a single novel to Obsidian"""
        scraper = NovelScraper(self.config)  # Just for folder name helper
        folder_name = scraper.get_folder_name(novel['name'])

        src_dir = Path(self.config.staging_dir) / folder_name
        dst_dir = obsidian_path / folder_name

        if not src_dir.exists():
            print(f"No files to move for: {novel['name']}")
            return

        # Get chapters not yet in Obsidian
        with self.db:
            chapters = self.db.get_chapters(novel['id'], in_obsidian=False)

        if not chapters:
            print(f"All chapters already in Obsidian: {novel['name']}")
            return

        # Create destination if needed
        dst_dir.mkdir(parents=True, exist_ok=True)

        moved = []
        for chapter in chapters:
            if chapter['file_path']:
                src_file = Path(resolve_path(chapter['file_path']))
                if src_file.exists():
                    dst_file = dst_dir / src_file.name
                    shutil.copy2(src_file, dst_file)
                    moved.append(chapter['chapter_num'])

        # Also copy index file
        index_name = f"{folder_name.replace(' ', '_')}_Index.md"
        src_index = src_dir / index_name
        if src_index.exists():
            shutil.copy2(src_index, dst_dir / index_name)

        # Mark as moved
        with self.db:
            self.db.mark_chapters_moved(novel['id'], moved)

        # Rebuild nav in vault for all chapters (covers boundary prev/next after new batch)
        with self.db:
            all_chapters = self.db.get_chapters(novel['id'])
            all_chapter_nums = [c['chapter_num'] for c in all_chapters]
        scraper = NovelScraper(self.config)
        scraper.update_chapter_navigation(novel['name'], all_chapter_nums, target_dir=obsidian_path, only=moved)

        print(f"Moved {len(moved)} chapters to Obsidian: {novel['name']}")

    def scan_obsidian(self):
        """Scan Obsidian vault and import existing novels"""
        obsidian_path = self.config.obsidian_vault
        if not obsidian_path:
            print("Error: Obsidian vault path not configured")
            return

        obsidian_path = Path(obsidian_path).expanduser()
        if not obsidian_path.exists():
            print(f"Error: Path does not exist: {obsidian_path}")
            return

        print(f"Scanning: {obsidian_path}\n")

        imported_novels = 0
        imported_chapters = 0

        for novel_dir in obsidian_path.iterdir():
            if not novel_dir.is_dir():
                continue

            # Find chapter files
            chapter_files = list(novel_dir.glob("[0-9][0-9][0-9][0-9] - *.md"))
            if not chapter_files:
                continue

            novel_name = novel_dir.name
            print(f"Found: {novel_name}/")

            # Extract chapter numbers
            chapter_nums = []
            for f in chapter_files:
                match = re.match(r'(\d{4}) - ', f.name)
                if match:
                    chapter_nums.append(int(match.group(1)))

            if not chapter_nums:
                continue

            chapter_nums.sort()
            print(f"  - {len(chapter_nums)} chapters ({min(chapter_nums)}-{max(chapter_nums)})")

            # Add to database or update existing
            with self.db:
                # Check if novel already exists (by name)
                novel = self.db.get_novel(name=novel_name)

                if not novel:
                    # Add new novel (imported without URL)
                    try:
                        self.db.conn.execute("""
                            INSERT INTO novels (id, name, slug, url, site, status)
                            VALUES (nextval('novels_id_seq'), ?, ?, ?, ?, ?)
                        """, [novel_name, novel_name.lower().replace(' ', '-'),
                              '', 'imported', 'unknown'])
                        novel = self.db.get_novel(name=novel_name)
                    except duckdb.ConstraintException:
                        pass

                if novel:
                    for num in chapter_nums:
                        filepath = str(novel_dir / f"{num:04d} - {novel_name}.md")
                        self.db.add_chapter(novel['id'], num, None, stored_path(filepath), None)
                        self.db.mark_chapters_moved(novel['id'], [num])
                    imported_chapters += len(chapter_nums)

            imported_novels += 1

        print(f"\nImported: {imported_novels} novels, {imported_chapters} chapters")

    def nav_update(self, name=None, all_novels=False, vault=False):
        """Rebuild prev/next/index navigation for chapters in staging or vault."""
        target_dir = None
        if vault:
            obsidian_path = self.config.obsidian_vault
            if not obsidian_path:
                print("Error: Obsidian vault path not configured")
                return
            target_dir = str(Path(obsidian_path).expanduser())

        with self.db:
            if all_novels:
                novels = self.db.list_novels()
            elif name:
                novel = self.db.get_novel(name=name)
                if not novel:
                    print(f"Error: Novel '{name}' not found")
                    return
                novels = [novel]
            else:
                print("Error: Specify --name or --all")
                return

        scraper = NovelScraper(self.config)
        for novel in novels:
            with self.db:
                chapters = self.db.get_chapters(novel['id'])
            chapter_nums = [c['chapter_num'] for c in chapters]
            if not chapter_nums:
                print(f"No chapters tracked for: {novel['name']}")
                continue
            scraper.create_index_file(novel['name'], chapter_nums)
            scraper.update_chapter_navigation(novel['name'], chapter_nums, target_dir=target_dir)
            location = f"vault ({target_dir})" if vault else "staging"
            print(f"Updated nav for {novel['name']}: {len(chapter_nums)} chapters [{location}]")
