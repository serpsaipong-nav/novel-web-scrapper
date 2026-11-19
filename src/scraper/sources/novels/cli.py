import time
import argparse
from pathlib import Path
from scraper.sources.novels.config import Config
from scraper.sources.novels.manager import NovelManager
from scraper.sources.novels.base import NovelScraper
from scraper.sources.novels.registry import extract_slug_from_url, get_scraper_for_url


def legacy_scrape(args, config):
    """Legacy scrape command for one-time scraping"""
    scraper, site = get_scraper_for_url(args.url, config)
    if not scraper:
        print(f"Error: Unsupported site: {args.url}")
        return

    slug = extract_slug_from_url(args.url, site)
    if not slug:
        print("Error: Could not extract novel slug from URL")
        return

    print("=" * 60)
    print("Novel Scraper for Obsidian")
    print(f"Site: {site}")
    print(f"Novel: {args.name}")
    print(f"Slug: {slug}")
    print(f"Chapters: {args.start} to {args.end}")
    print(f"Output: {config.staging_dir}")
    print("=" * 60)

    # Get chapter list
    chapters = scraper.get_chapter_list(slug)
    if not chapters:
        print("Failed to fetch chapter list!")
        return

    print(f"Found {len(chapters)} chapters")

    # Filter by range
    chapters = [c for c in chapters if args.start <= c['num'] <= args.end]

    if not chapters:
        print("No chapters in the specified range!")
        return

    print(f"Scraping {len(chapters)} chapters\n")

    successful = 0
    failed = 0
    chapter_nums = []

    for i, chapter in enumerate(chapters):
        print(f"[{i+1}/{len(chapters)}] Chapter {chapter['num']}...", end=" ", flush=True)

        title, content = scraper.scrape_chapter_by_url(chapter['url'])

        if content:
            scraper.save_chapter(args.name, chapter['num'], title, content)
            chapter_nums.append(chapter['num'])
            print(f"OK ({len(content)} chars)")
            successful += 1
        else:
            print("FAILED")
            failed += 1

        if i < len(chapters) - 1:
            time.sleep(args.delay)

    if successful > 0:
        scraper.create_index_file(args.name, chapter_nums)

    print(f"\n{'='*60}")
    print(f"Complete: {successful} successful, {failed} failed")
    print(f"Output folder: {scraper.get_folder_name(args.name)}")
    print("=" * 60)


def main():
    parser = argparse.ArgumentParser(
        description='Novel Scraper with DuckDB tracking and Obsidian integration',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Add a novel to track
  %(prog)s add --url "https://lightnovelstranslations.com/novel/..." --name "Novel Name"

  # Check for new chapters
  %(prog)s check

  # Download new chapters
  %(prog)s sync --all

  # Move to Obsidian
  %(prog)s move --all

  # Legacy one-time scrape
  %(prog)s scrape --url "..." --name "..." --start 1 --end 100
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # Add command
    add_parser = subparsers.add_parser('add', help='Add a novel to track')
    add_parser.add_argument('--url', '-u', required=True, help='Novel URL')
    add_parser.add_argument('--name', '-n', required=True, help='Novel name')

    # List command
    list_parser = subparsers.add_parser('list', help='List tracked novels')
    list_parser.add_argument('--json', action='store_true', help='Output as JSON')

    # Remove command
    remove_parser = subparsers.add_parser('remove', help='Remove a novel')
    remove_parser.add_argument('name', help='Novel name')

    # Set status command
    clean_parser = subparsers.add_parser('clean-watermarks', help='Strip source watermarks from saved chapters')
    clean_parser.add_argument('--vault', action='store_true', help='Clean the Obsidian vault (default: staging)')
    clean_parser.add_argument('--apply', action='store_true', help='Rewrite files (default: dry run)')

    seturl_parser = subparsers.add_parser('set-url', help='Move a novel to another supported site (keeps chapters)')
    seturl_parser.add_argument('name', help='Novel name')
    seturl_parser.add_argument('url', help='New novel URL')

    status_parser = subparsers.add_parser('set-status', help='Set novel status')
    status_parser.add_argument('name', help='Novel name')
    status_parser.add_argument('status', choices=['ongoing', 'completed', 'hiatus', 'dropped'],
                               help='Novel status')

    # Check command
    check_parser = subparsers.add_parser('check', help='Check for new chapters')
    check_parser.add_argument('--name', '-n', help='Novel name (or check all)')
    check_parser.add_argument('--json', action='store_true', help='Output as JSON')

    # Sync command
    sync_parser = subparsers.add_parser('sync', help='Download new chapters')
    sync_parser.add_argument('--name', '-n', help='Novel name')
    sync_parser.add_argument('--all', action='store_true', help='Sync all novels')
    sync_parser.add_argument('--sequential', action='store_true', help='Download sequentially (not parallel)')

    # Move command
    move_parser = subparsers.add_parser('move', help='Move chapters to Obsidian')
    move_parser.add_argument('--name', '-n', help='Novel name')
    move_parser.add_argument('--all', action='store_true', help='Move all novels')

    # Scan Obsidian command
    scan_parser = subparsers.add_parser('scan-obsidian', help='Import existing novels from Obsidian')

    # Nav update command
    nav_parser = subparsers.add_parser('nav-update', help='Rebuild prev/next/index nav on chapter files')
    nav_parser.add_argument('--name', '-n', help='Novel name')
    nav_parser.add_argument('--all', action='store_true', help='Update all novels')
    nav_parser.add_argument('--vault', action='store_true', help='Target Obsidian vault (default: staging)')

    # Config command
    config_parser = subparsers.add_parser('config', help='View/set configuration')
    config_parser.add_argument('action', choices=['show', 'set'], help='Action')
    config_parser.add_argument('key', nargs='?', help='Config key (section.key)')
    config_parser.add_argument('value', nargs='?', help='Value to set')

    # Legacy scrape command
    scrape_parser = subparsers.add_parser('scrape', help='Legacy: one-time scrape')
    scrape_parser.add_argument('--url', '-u', required=True, help='Novel URL')
    scrape_parser.add_argument('--name', '-n', required=True, help='Novel name')
    scrape_parser.add_argument('--start', '-s', type=int, default=1, help='Start chapter')
    scrape_parser.add_argument('--end', '-e', type=int, required=True, help='End chapter')
    scrape_parser.add_argument('--delay', '-d', type=float, default=1.5, help='Delay between requests')

    args = parser.parse_args()

    # Load config
    config = Config()
    config.load()

    # Handle commands
    if args.command == 'add':
        manager = NovelManager(config)
        manager.add_novel(args.url, args.name)

    elif args.command == 'list':
        manager = NovelManager(config)
        manager.list_novels(json_output=args.json)

    elif args.command == 'remove':
        manager = NovelManager(config)
        manager.remove_novel(args.name)

    elif args.command == 'clean-watermarks':
        root = Path(config.obsidian_vault if args.vault else config.staging_dir)
        scraper = NovelScraper(config)
        changed = {}
        for f in sorted(root.glob('*/*.md')):
            text = f.read_text(encoding='utf-8')
            cleaned = scraper.strip_watermarks(text)
            if cleaned != text:
                changed[f.parent.name] = changed.get(f.parent.name, 0) + 1
                if args.apply:
                    f.write_text(cleaned, encoding='utf-8')
        for novel, n in sorted(changed.items()):
            print(f"{novel}: {n} files")
        verb = 'Cleaned' if args.apply else 'Would clean (dry run, pass --apply)'
        print(f"{verb}: {sum(changed.values())} files in {root}")

    elif args.command == 'set-url':
        scraper, site = get_scraper_for_url(args.url, config)
        slug = extract_slug_from_url(args.url, site) if scraper else None
        if not slug:
            print(f"Error: Unsupported or unparseable URL: {args.url}")
            return
        manager = NovelManager(config)
        with manager.db:
            novel = manager.db.get_novel(name=args.name)
            if not novel:
                print(f"Error: Novel '{args.name}' not found")
            else:
                manager.db.set_novel_source(novel['id'], args.url, slug, site)
                print(f"'{args.name}' now tracks {site} ({slug})")

    elif args.command == 'set-status':
        manager = NovelManager(config)
        with manager.db:
            novel = manager.db.get_novel(name=args.name)
            if not novel:
                print(f"Error: Novel '{args.name}' not found")
            else:
                manager.db.update_novel(novel['id'], status=args.status)
                print(f"Set '{args.name}' status to: {args.status}")

    elif args.command == 'check':
        manager = NovelManager(config)
        manager.check_novels(name=args.name, json_output=args.json)

    elif args.command == 'sync':
        manager = NovelManager(config)
        manager.sync_novel(name=args.name, all_novels=args.all, parallel=not args.sequential)

    elif args.command == 'move':
        manager = NovelManager(config)
        manager.move_to_obsidian(name=args.name, all_novels=args.all)

    elif args.command == 'scan-obsidian':
        manager = NovelManager(config)
        manager.scan_obsidian()

    elif args.command == 'nav-update':
        manager = NovelManager(config)
        manager.nav_update(name=args.name, all_novels=args.all, vault=args.vault)

    elif args.command == 'config':
        if args.action == 'show':
            print(f"Config file: {config.config_file}")
            print(f"Local config: {config.local_config_file}")
            print()
            print(f"staging_dir: {config.staging_dir}")
            print(f"obsidian_vault: {config.obsidian_vault or '(not set)'}")
            print(f"database: {config.database_path}")
            print(f"delay: {config.delay}")
            print(f"max_workers: {config.max_workers}")
        elif args.action == 'set':
            if not args.key or not args.value:
                print("Usage: config set <key> <value>")
                print("Example: config set obsidian_vault /path/to/vault")
                return
            # Parse key as section.key or just key (defaults to paths section)
            if '.' in args.key:
                section, key = args.key.split('.', 1)
            else:
                section = 'paths'
                key = args.key
            config.set(section, key, args.value)
            print(f"Set {section}.{key} = {args.value}")

    elif args.command == 'scrape':
        legacy_scrape(args, config)

    else:
        parser.print_help()
