import argparse
from scraper.sources.raindrop.config import Config
from scraper.sources.raindrop.manager import RaindropManager


def main():
    parser = argparse.ArgumentParser(
        description='Raindrop.io Bookmark Scraper - Download bookmarked pages as Obsidian markdown',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Discover bookmarks from Raindrop.io
  %(prog)s discover

  # Discover without Medium routing
  %(prog)s discover --no-route-medium

  # Download all pending bookmarks
  %(prog)s scrape

  # Download a single bookmark by Raindrop ID
  %(prog)s scrape --id 123456

  # Download first 10 pending bookmarks
  %(prog)s scrape --limit 10

  # Download in parallel
  %(prog)s scrape --parallel

  # List bookmarks by status
  %(prog)s list --status downloaded

  # Show statistics
  %(prog)s status

  # Move to Obsidian
  %(prog)s move --all

  # Retry failed bookmarks
  %(prog)s retry

  # Show failure report (for LLM consumption)
  %(prog)s fix
  %(prog)s fix --json
  %(prog)s fix --id 123456
  %(prog)s fix --limit 5

  # Configuration
  %(prog)s config show
  %(prog)s config set test_token "YOUR_TOKEN"
  %(prog)s config set obsidian_vault "/path/to/vault"
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # Discover
    discover_parser = subparsers.add_parser('discover', help='Fetch bookmarks from Raindrop.io API')
    discover_parser.add_argument('--no-route-medium', action='store_true',
                                 help='Do not route Medium URLs to Medium scraper')

    # Scrape
    scrape_parser = subparsers.add_parser('scrape', help='Download pending bookmarks')
    scrape_parser.add_argument('--id', type=int, help='Download a specific bookmark by Raindrop ID')
    scrape_parser.add_argument('--limit', type=int, help='Limit number of bookmarks to download')
    scrape_parser.add_argument('--parallel', action='store_true',
                               help='Download in parallel (default 4 workers)')
    scrape_parser.add_argument('--sequential', action='store_true',
                               help='Download sequentially (default)')
    scrape_parser.add_argument('--workers', type=int,
                               help='Number of parallel workers (implies --parallel)')

    # List
    list_parser = subparsers.add_parser('list', help='List bookmarks')
    list_parser.add_argument('--status',
                             choices=['pending', 'downloaded', 'failed', 'skipped_medium'],
                             help='Filter by status')
    list_parser.add_argument('--json', action='store_true', help='Output as JSON')

    # Status
    subparsers.add_parser('status', help='Show summary statistics')

    # Move
    move_parser = subparsers.add_parser('move', help='Move downloaded bookmarks to Obsidian vault')
    move_parser.add_argument('--all', action='store_true', required=True,
                             help='Move all downloaded bookmarks')

    # Retry
    subparsers.add_parser('retry', help='Reset failed bookmarks to pending')

    # Fix
    fix_parser = subparsers.add_parser('fix', help='Show detailed failure report for LLM consumption')
    fix_parser.add_argument('--id', type=int, help='Show details for a single bookmark by Raindrop ID')
    fix_parser.add_argument('--limit', type=int, help='Limit number of failed bookmarks to show')
    fix_parser.add_argument('--json', action='store_true', help='Output as JSON')
    fix_parser.add_argument('--auto', action='store_true', help='Auto-fix via Ollama (requires ollama_url config)')

    # Config
    config_parser = subparsers.add_parser('config', help='View/set configuration')
    config_parser.add_argument('action', choices=['show', 'set'], help='Action')
    config_parser.add_argument('key', nargs='?', help='Config key')
    config_parser.add_argument('value', nargs='?', help='Value to set')

    args = parser.parse_args()

    config = Config()
    config.load()
    manager = RaindropManager(config)

    if args.command == 'discover':
        route_medium = not args.no_route_medium
        manager.discover(route_medium=route_medium)

    elif args.command == 'scrape':
        parallel = args.parallel or bool(args.workers)
        if args.sequential:
            parallel = False
        if args.workers:
            config.set('max_workers', args.workers)
            config.load()
        manager.scrape(bookmark_id=args.id, limit=args.limit, parallel=parallel)

    elif args.command == 'list':
        manager.list_bookmarks(status=args.status, json_output=args.json)

    elif args.command == 'status':
        manager.show_status()

    elif args.command == 'move':
        manager.move_to_obsidian(all_bookmarks=args.all)

    elif args.command == 'retry':
        manager.retry_failed()

    elif args.command == 'fix':
        manager.show_fix_report(
            raindrop_id=args.id, limit=args.limit,
            json_output=args.json, auto=args.auto,
        )

    elif args.command == 'config':
        if args.action == 'show':
            manager.show_config()
        elif args.action == 'set':
            if not args.key or args.value is None:
                print("Usage: config set <key> <value>")
                print("Example: config set test_token YOUR_TOKEN")
                return
            manager.set_config(args.key, args.value)

    else:
        parser.print_help()
