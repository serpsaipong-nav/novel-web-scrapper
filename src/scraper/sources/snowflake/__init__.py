"""Snowflake Blog Scraper - Scrapes Snowflake blog posts to Obsidian markdown.

Fetches blog post URLs from sitemap XML, then downloads content via standard
HTTP requests + BeautifulSoup HTML parsing (no browser required). Saves as
Obsidian markdown with tags: clippings, snowflake.

Commands:
    discover    Fetch sitemap and add new posts to database
    scrape      Download pending blog posts
    list        List blog posts by status
    status      Show summary statistics
    move        Move downloaded posts to Obsidian vault
    retry       Reset failed posts to pending
    config      View/set configuration
"""
from scraper.sources.snowflake.config import Config
from scraper.sources.snowflake.db import SnowflakeDatabase
from scraper.sources.snowflake.client import SnowflakeScraper
from scraper.sources.snowflake.manager import SnowflakeManager
from scraper.sources.snowflake.cli import main

__all__ = ['Config', 'SnowflakeDatabase', 'SnowflakeScraper', 'SnowflakeManager', 'main']
