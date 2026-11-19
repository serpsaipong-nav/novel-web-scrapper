from scraper.core.config import SectionConfig
from scraper.paths import resolve_path, stored_path


class Config(SectionConfig):
    """Configuration manager for Snowflake blog scraper (reads [snowflake] section from TOML)"""

    SECTION = 'snowflake'

    DEFAULT_CONFIG = {
        'snowflake': {
            'staging_dir': 'data/staging/snowflake',
            'obsidian_vault': '',
            'database': 'data/db/snowflake.db',
            'delay': 1.0,
            'max_retries': 3,
            'max_workers': 4,
        }
    }

    @property
    def staging_dir(self):
        return resolve_path(self.get('staging_dir', 'data/staging/snowflake'))

    @property
    def obsidian_vault(self):
        return self.get('obsidian_vault', '')

    @property
    def database_path(self):
        return resolve_path(self.get('database', 'data/db/snowflake.db'))

    @property
    def delay(self):
        return float(self.get('delay', 1.0))

    @property
    def max_retries(self):
        return int(self.get('max_retries', 3))

    @property
    def max_workers(self):
        return int(self.get('max_workers', 4))
