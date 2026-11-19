"""Documentation Site Scraper - Scrapes documentation sites to Obsidian markdown.

Scrapes full documentation from Snowflake and Soda (extensible to more sites),
saving each page as Obsidian markdown with DuckDB tracking and Obsidian vault
integration matching the existing scraper pipeline.

Commands:
    discover    Discover pages from documentation sites
    scrape      Download pending pages as markdown
    list        List pages by status
    status      Show summary statistics
    move        Move downloaded pages to Obsidian vault
    retry       Reset failed pages to pending
    config      View/set configuration
"""
from scraper.sources.docs.config import Config
from scraper.sources.docs.db import DocsDatabase
from scraper.sources.docs.base import SITE_SCRAPERS, BaseSiteScraper, register_site
from scraper.sources.docs import sites  # noqa: F401  (importing registers every site scraper)
from scraper.sources.docs.manager import DocsManager
from scraper.sources.docs.cli import main

__all__ = ["Config", "DocsDatabase", "SITE_SCRAPERS", "BaseSiteScraper", "register_site", "DocsManager", "main"]
