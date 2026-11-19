import sys
import argparse
from scraper.sources.snowflake.manager import SnowflakeManager


def main():
    parser = argparse.ArgumentParser(
        description='Snowflake Blog Scraper - Download blog posts as Obsidian markdown',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Discover blog posts from sitemap
  %(prog)s discover

  # Download all pending posts
  %(prog)s scrape

  # Download in parallel
  %(prog)s scrape --parallel

  # Download a single post
  %(prog)s scrape --slug "introducing-snowpark"

  # Download first 50 pending posts
  %(prog)s scrape --limit 50

  # List posts by status
  %(prog)s list --status downloaded

  # Show statistics
  %(prog)s status

  # Move to Obsidian
  %(prog)s move --all

  # Retry failed posts
  %(prog)s retry

  # Configuration
  %(prog)s config show
  %(prog)s config set obsidian_vault "/path/to/vault"
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='Commands')

    # Discover
    subparsers.add_parser('discover', help='Fetch sitemap and add new posts to database')

    # Scrape
    scrape_parser = subparsers.add_parser('scrape', help='Download pending blog posts')
    scrape_parser.add_argument('--slug', help='Download a specific post by slug')
    scrape_parser.add_argument('--limit', type=int, help='Limit number of posts to download')
    scrape_parser.add_argument('--parallel', action='store_true',
                               help='Download in parallel (default 4 workers)')
    scrape_parser.add_argument('--sequential', action='store_true',
                               help='Download sequentially (default)')
    scrape_parser.add_argument('--workers', type=int,
                               help='Number of parallel workers (implies --parallel)')

    # List
    list_parser = subparsers.add_parser('list', help='List blog posts')
    list_parser.add_argument('--status', choices=['pending', 'downloaded', 'failed'],
                             help='Filter by status')
    list_parser.add_argument('--json', action='store_true', help='Output as JSON')

    # Status
    subparsers.add_parser('status', help='Show summary statistics')

    # Move
    move_parser = subparsers.add_parser('move', help='Move downloaded posts to Obsidian vault')
    move_parser.add_argument('--all', action='store_true', help='Move all downloaded posts')

    # Retry
    subparsers.add_parser('retry', help='Reset failed posts to pending')

    # Config
    config_parser = subparsers.add_parser('config', help='View/set configuration')
    config_subparsers = config_parser.add_subparsers(dest='config_command')
    config_subparsers.add_parser('show', help='Show current config')
    config_set_parser = config_subparsers.add_parser('set', help='Set a config value')
    config_set_parser.add_argument('key', help='Config key')
    config_set_parser.add_argument('value', help='Config value')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    manager = SnowflakeManager()

    if args.command == 'discover':
        manager.discover()

    elif args.command == 'scrape':
        parallel = args.parallel or (args.workers is not None)
        if args.workers:
            manager.config.set('max_workers', args.workers)
        manager.scrape(
            slug=args.slug,
            limit=args.limit,
            parallel=parallel,
        )

    elif args.command == 'list':
        manager.list_posts(
            status=args.status,
            json_output=args.json,
        )

    elif args.command == 'status':
        manager.show_status()

    elif args.command == 'move':
        manager.move_to_obsidian(all_posts=args.all)

    elif args.command == 'retry':
        manager.retry_failed()

    elif args.command == 'config':
        if args.config_command == 'show':
            manager.show_config()
        elif args.config_command == 'set':
            manager.set_config(args.key, args.value)
        else:
            config_parser.print_help()

    else:
        parser.print_help()
        sys.exit(1)
