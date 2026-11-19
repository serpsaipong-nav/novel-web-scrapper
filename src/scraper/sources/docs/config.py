from scraper.core.config import SectionConfig
from scraper.paths import resolve_path


class Config(SectionConfig):
    """Configuration manager for docs scraper (reads [docs] section from TOML)"""

    SECTION = 'docs'

    DEFAULT_CONFIG = {
        'docs': {
            'staging_dir': 'data/staging/docs',
            'obsidian_vault': '',
            'database': 'data/db/docs.db',
            'delay': 1.0,
            'max_retries': 3,
            'max_workers': 4,
            'aws_paths': [],
            'databricks_paths': ['aws/en', 'azure/en', 'gcp/en'],
        }
    }

    @property
    def staging_dir(self):
        return resolve_path(self.get('staging_dir', 'data/staging/docs'))

    @property
    def obsidian_vault(self):
        return self.get('obsidian_vault', '')

    @property
    def database_path(self):
        return resolve_path(self.get('database', 'data/db/docs.db'))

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
    def aws_paths(self):
        return self.get('aws_paths', [])

    @property
    def databricks_paths(self):
        return self.get('databricks_paths', ['aws/en', 'azure/en', 'gcp/en'])
