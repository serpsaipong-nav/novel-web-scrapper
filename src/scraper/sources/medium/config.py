from scraper.core.config import SectionConfig
from scraper.paths import resolve_path, stored_path


class Config(SectionConfig):
    """Configuration manager for Medium scraper (reads [medium] section from TOML)"""

    SECTION = 'medium'

    DEFAULT_CONFIG = {
        'medium': {
            'staging_dir': 'data/staging/medium',
            'obsidian_vault': '',
            'database': 'data/db/medium.db',
            'delay': 1.0,
            'max_retries': 3,
            'max_workers': 4,
            'users': [],
            'sid': '',
            'uid': '',
        }
    }

    @property
    def staging_dir(self):
        return resolve_path(self.get('staging_dir', 'data/staging/medium'))

    @property
    def obsidian_vault(self):
        return self.get('obsidian_vault', '')

    @property
    def database_path(self):
        return resolve_path(self.get('database', 'data/db/medium.db'))

    @property
    def delay(self):
        return float(self.get('delay', 1.0))

    @property
    def max_retries(self):
        return int(self.get('max_retries', 3))

    @property
    def max_workers(self):
        return int(self.get('max_workers', 4))

    @property
    def users(self):
        return self.get('users', [])

    @property
    def sid(self):
        return self.get('sid', '')

    @property
    def uid(self):
        return self.get('uid', '')
