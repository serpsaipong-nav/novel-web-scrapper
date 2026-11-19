from scraper.core.config import SectionConfig
from scraper.paths import resolve_path, stored_path


class Config(SectionConfig):
    """Configuration manager for Raindrop scraper (reads [raindrop] section from TOML)"""

    SECTION = 'raindrop'

    DEFAULT_CONFIG = {
        'raindrop': {
            'test_token': '',
            'staging_dir': 'data/staging/raindrop',
            'obsidian_vault': '',
            'database': 'data/db/raindrop.db',
            'delay': 1.0,
            'max_retries': 3,
            'max_workers': 4,
            'route_medium': True,
            'medium_domains': [],
            'ollama_url': '',
            'ollama_model': '',
        }
    }

    def get_medium_database(self):
        """Get the Medium database path from [medium] section"""
        if self._config is None:
            self.load()
        return resolve_path(self._config.get('medium', {}).get('database', 'data/db/medium.db'))

    @property
    def test_token(self):
        return self.get('test_token', '')

    @property
    def staging_dir(self):
        return resolve_path(self.get('staging_dir', 'data/staging/raindrop'))

    @property
    def obsidian_vault(self):
        return self.get('obsidian_vault', '')

    @property
    def database_path(self):
        return resolve_path(self.get('database', 'data/db/raindrop.db'))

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
    def route_medium(self):
        return bool(self.get('route_medium', True))

    @property
    def medium_domains(self):
        return self.get('medium_domains', [])
