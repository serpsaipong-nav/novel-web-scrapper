import argparse
from scraper.sources.medium.config import Config
from scraper.sources.medium.manager import MediumManager


def main():
    parser = argparse.ArgumentParser(
        description='Medium Blog Scraper - Download Medium posts as Obsidian markdown',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Add a Medium user to track
  %(prog)s add-user vutrinh274

  # Discover posts from RSS feed
  %(prog)s discover

  # Convert all pending posts to markdown
  %(prog)s scrape

  # Convert a single post by slug
  %(prog)s scrape --slug "some-post-slug-abc123"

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

    # Add user
    add_user_parser = subparsers.add_parser('add-user', help='Add a Medium username to track')
    add_user_parser.add_argument('username', help='Medium username (with or without @)')

    # Remove user
    remove_user_parser = subparsers.add_parser('remove-user', help='Remove a tracked Medium username')
    remove_user_parser.add_argument('username', help='Medium username (with or without @)')

    # Discover
    discover_parser = subparsers.add_parser('discover', help='Fetch RSS feed and add new posts to database')
    discover_parser.add_argument('--user', help='Discover for a specific user only')

    # Scrape
    scrape_parser = subparsers.add_parser('scrape', help='Convert pending posts to markdown')
    scrape_parser.add_argument('--slug', help='Convert a specific post by slug')
    scrape_parser.add_argument('--limit', type=int, help='Limit number of posts to convert')
    scrape_parser.add_argument('--parallel', action='store_true',
                               help='Convert in parallel (default 4 workers)')
    scrape_parser.add_argument('--sequential', action='store_true',
                               help='Convert sequentially (default)')
    scrape_parser.add_argument('--workers', type=int,
                               help='Number of parallel workers (implies --parallel)')

    # List
    list_parser = subparsers.add_parser('list', help='List Medium posts')
    list_parser.add_argument('--status', choices=['pending', 'downloaded', 'failed'],
                             help='Filter by status')
    list_parser.add_argument('--user', help='Filter by username')
    list_parser.add_argument('--json', action='store_true', help='Output as JSON')

    # Status
    status_parser = subparsers.add_parser('status', help='Show summary statistics')
    status_parser.add_argument('--user', help='Show status for a specific user')

    # Move
    move_parser = subparsers.add_parser('move', help='Move downloaded posts to Obsidian vault')
    move_parser.add_argument('--all', action='store_true', required=True,
                             help='Move all downloaded posts')

    # Retry
    subparsers.add_parser('retry', help='Reset failed posts to pending')

    # Link series
    link_series_parser = subparsers.add_parser(
        'link-series',
        help='Detect multi-part series and add Obsidian [[wiki links]] between them')
    link_series_parser.add_argument(
        '--vault', action='store_true',
        help='Also patch files already moved to the Obsidian vault')

    # Config
    config_parser = subparsers.add_parser('config', help='View/set configuration')
    config_parser.add_argument('action', choices=['show', 'set'], help='Action')
    config_parser.add_argument('key', nargs='?', help='Config key')
    config_parser.add_argument('value', nargs='?', help='Value to set')

    args = parser.parse_args()

    config = Config()
    config.load()
    manager = MediumManager(config)

    if args.command == 'add-user':
        manager.add_user(args.username)

    elif args.command == 'remove-user':
        manager.remove_user(args.username)

    elif args.command == 'discover':
        manager.discover(username=args.user)

    elif args.command == 'scrape':
        parallel = args.parallel or bool(args.workers)
        if args.sequential:
            parallel = False
        if args.workers:
            config.set('max_workers', args.workers)
            config.load()
        manager.scrape(slug=args.slug, limit=args.limit, parallel=parallel)

    elif args.command == 'list':
        manager.list_posts(status=args.status, username=args.user,
                           json_output=args.json)

    elif args.command == 'status':
        manager.show_status(username=args.user)

    elif args.command == 'move':
        manager.move_to_obsidian(all_posts=args.all)

    elif args.command == 'retry':
        manager.retry_failed()

    elif args.command == 'link-series':
        manager.link_series(vault=args.vault)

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
