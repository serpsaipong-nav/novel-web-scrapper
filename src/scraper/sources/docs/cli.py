import argparse
from scraper.sources.docs.config import Config
from scraper.sources.docs.manager import DocsManager
from scraper.sources.docs.base import SITE_SCRAPERS


def main():
    parser = argparse.ArgumentParser(
        description='Documentation Site Scraper - Download doc sites as Obsidian markdown',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Discover all documentation pages
  %(prog)s discover
  %(prog)s discover --site snowflake
  %(prog)s discover --site soda

  # Download pending pages
  %(prog)s scrape --site soda --limit 5
  %(prog)s scrape --site snowflake --limit 5
  %(prog)s scrape --parallel

  # Download a specific page by slug
  %(prog)s scrape --site snowflake --slug guides/data-loading

  # List pages
  %(prog)s list --site snowflake --status downloaded
  %(prog)s list --json

  # Show statistics
  %(prog)s status
  %(prog)s status --site soda

  # Move to Obsidian
  %(prog)s move --all

  # Retry failed pages
  %(prog)s retry --site snowflake

  # Configuration
  %(prog)s config show
  %(prog)s config set obsidian_vault "/path/to/vault"
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # Discover
    discover_parser = subparsers.add_parser('discover', help='Discover pages from documentation sites')
    discover_parser.add_argument('--site', choices=list(SITE_SCRAPERS.keys()),
                                 help='Only discover from this site')

    # Scrape
    scrape_parser = subparsers.add_parser('scrape', help='Download pending pages')
    scrape_parser.add_argument('--site', choices=list(SITE_SCRAPERS.keys()),
                                help='Only scrape this site')
    scrape_parser.add_argument('--limit', type=int, help='Limit number of pages to download')
    scrape_parser.add_argument('--slug', type=str, help='Download a specific page by slug')
    scrape_parser.add_argument('--slug-prefix', type=str,
                                help='Only scrape pages whose slug starts with this prefix (e.g. aws/)')
    scrape_parser.add_argument('--parallel', action='store_true',
                                help='Download in parallel (default 4 workers)')
    scrape_parser.add_argument('--workers', type=int,
                                help='Number of parallel workers (implies --parallel)')

    # List
    list_parser = subparsers.add_parser('list', help='List pages')
    list_parser.add_argument('--site', choices=list(SITE_SCRAPERS.keys()),
                              help='Filter by site')
    list_parser.add_argument('--status', choices=['pending', 'downloaded', 'failed'],
                              help='Filter by status')
    list_parser.add_argument('--json', action='store_true', help='Output as JSON')

    # Status
    status_parser = subparsers.add_parser('status', help='Show summary statistics')
    status_parser.add_argument('--site', choices=list(SITE_SCRAPERS.keys()),
                                help='Show status for this site only')

    # Move
    move_parser = subparsers.add_parser('move', help='Move downloaded pages to Obsidian vault')
    move_parser.add_argument('--all', action='store_true', required=True,
                              help='Move all downloaded pages')
    move_parser.add_argument('--site', choices=list(SITE_SCRAPERS.keys()),
                              help='Only move pages from this site')

    # Retry
    retry_parser = subparsers.add_parser('retry', help='Reset failed pages to pending')
    retry_parser.add_argument('--site', choices=list(SITE_SCRAPERS.keys()),
                               help='Only retry this site')
    retry_parser.add_argument('--force', action='store_true',
                               help='Also reset already-downloaded pages (full re-scrape)')

    # Config
    config_parser = subparsers.add_parser('config', help='View/set configuration')
    config_parser.add_argument('action', choices=['show', 'set'], help='Action')
    config_parser.add_argument('key', nargs='?', help='Config key')
    config_parser.add_argument('value', nargs='?', help='Value to set')

    args = parser.parse_args()

    config = Config()
    config.load()
    manager = DocsManager(config)

    if args.command == 'discover':
        manager.discover(site=args.site)

    elif args.command == 'scrape':
        parallel = args.parallel or bool(args.workers)
        if args.workers:
            config.set('max_workers', args.workers)
            config.load()
        manager.scrape(site=args.site, limit=args.limit, slug=args.slug,
                       parallel=parallel, slug_prefix=args.slug_prefix)

    elif args.command == 'list':
        manager.list_pages(site=args.site, status=args.status, json_output=args.json)

    elif args.command == 'status':
        manager.show_status(site=args.site)

    elif args.command == 'move':
        manager.move_to_obsidian(all_pages=args.all, site=args.site)

    elif args.command == 'retry':
        manager.retry_failed(site=args.site, force=args.force)

    elif args.command == 'config':
        if args.action == 'show':
            manager.show_config()
        elif args.action == 'set':
            if not args.key or args.value is None:
                print("Usage: config set <key> <value>")
                print("Example: config set obsidian_vault /path/to/vault")
                return
            manager.set_config(args.key, args.value)

    else:
        parser.print_help()
