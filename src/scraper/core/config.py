"""Layered TOML configuration shared by every source.

Defaults (per class) < config.toml (committed) < config.local.toml (machine-specific, gitignored).
`set` only ever writes config.local.toml.
"""
import tomllib
from pathlib import Path

from scraper.paths import PROJECT_ROOT


class ConfigStore:
    """Section-aware config. Subclasses define DEFAULT_CONFIG = {section: {key: value}}."""

    DEFAULT_CONFIG = {}

    def __init__(self, config_dir=None):
        self.config_dir = Path(config_dir) if config_dir else PROJECT_ROOT
        self.config_file = self.config_dir / 'config.toml'
        self.local_config_file = self.config_dir / 'config.local.toml'
        self._config = None

    def load(self):
        """Load configuration from TOML files"""
        config = {}
        for key, val in self.DEFAULT_CONFIG.items():
            if isinstance(val, dict):
                config[key] = {}
                for k, v in val.items():
                    config[key][k] = v.copy() if isinstance(v, (dict, list)) else v
            else:
                config[key] = val

        for path in (self.config_file, self.local_config_file):
            if path.exists():
                with open(path, 'rb') as f:
                    self._merge_config(config, tomllib.load(f))

        self._config = config
        return config

    def _merge_config(self, base, override):
        """Deep merge override into base"""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._merge_config(base[key], value)
            else:
                base[key] = value

    def get(self, section, key, default=None):
        """Get a config value"""
        if self._config is None:
            self.load()
        return self._config.get(section, {}).get(key, default)

    def set(self, section, key, value):
        """Set a config value in the local config file, then reload"""
        local_config = {}
        if self.local_config_file.exists():
            with open(self.local_config_file, 'rb') as f:
                local_config = tomllib.load(f)

        local_config.setdefault(section, {})[key] = value

        self._write_toml(self.local_config_file, local_config)
        self._config = None
        self.load()

    def _write_toml(self, path, config):
        """Write config dict to TOML file"""
        lines = []
        for section, values in config.items():
            if isinstance(values, dict):
                lines.append(f'[{section}]')
                for key, value in values.items():
                    if isinstance(value, str):
                        lines.append(f'{key} = "{value}"')
                    elif isinstance(value, bool):
                        lines.append(f'{key} = {str(value).lower()}')
                    elif isinstance(value, list):
                        items = ', '.join(f'"{v}"' for v in value)
                        lines.append(f'{key} = [{items}]')
                    else:
                        lines.append(f'{key} = {value}')
                lines.append('')

        with open(path, 'w') as f:
            f.write('\n'.join(lines))


class SectionConfig(ConfigStore):
    """Config bound to a single [SECTION] table (blogs, medium, raindrop, snowflake, docs)."""

    SECTION = ''

    def get(self, key, default=None):
        """Get a config value from the source's section"""
        return super().get(self.SECTION, key, default)

    def set(self, key, value):
        """Set a config value in the source's section of the local config"""
        super().set(self.SECTION, key, value)
