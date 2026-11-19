from urllib.parse import urlparse
from scraper.core.config import ConfigStore
from scraper.paths import resolve_path, stored_path


class Config(ConfigStore):
    """Configuration manager with TOML support"""

    DEFAULT_CONFIG = {
        'paths': {
            'staging_dir': 'data/staging/novels',
            'obsidian_vault': '',
            'database': 'data/db/novels.db',
        },
        'scraper': {
            'delay': 1.5,
            'max_workers': 8,
            'max_retries': 3,
            'requests_per_second': 1.2,  # per site, shared by all workers
            'sites': {},                 # per-site overrides: {"freewebnovel.com": {"requests_per_second": 3}}
            'paused_sites': [],          # sites to skip entirely (e.g. while they block us)
        },
        'notifications': {
            'enabled': False,
            'discord_webhook': '',
            'telegram_bot_token': '',
            'telegram_chat_id': '',
        }
    }

    @property
    def staging_dir(self):
        return resolve_path(self.get('paths', 'staging_dir', 'data/staging/novels'))

    @property
    def obsidian_vault(self):
        return self.get('paths', 'obsidian_vault', '')

    @property
    def database_path(self):
        return resolve_path(self.get('paths', 'database', 'data/db/novels.db'))

    @property
    def delay(self):
        return self.get('scraper', 'delay', 1.5)

    @property
    def max_workers(self):
        return self.get('scraper', 'max_workers', 8)

    def requests_per_second(self, host):
        host = host.lower().removeprefix('www.')
        site = self.get('scraper', 'sites', {}).get(host, {})
        return site.get('requests_per_second', self.get('scraper', 'requests_per_second', 1.2))

    @property
    def max_retries(self):
        return self.get('scraper', 'max_retries', 3)

    @property
    def paused_sites(self):
        return [s.lower().removeprefix('www.') for s in self.get('scraper', 'paused_sites', [])]

    def is_paused(self, url):
        """True if the URL's host is on a site listed in [scraper] paused_sites."""
        if not url:
            return False
        host = (urlparse(url).hostname or '').lower().removeprefix('www.')
        return any(host == s or host.endswith('.' + s) for s in self.paused_sites)
