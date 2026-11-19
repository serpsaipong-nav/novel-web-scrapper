"""Site scrapers; importing each module registers it with @register_site (order = display order)."""
from scraper.sources.docs.sites import snowflake, soda, aws, databricks, claude_code  # noqa: F401
