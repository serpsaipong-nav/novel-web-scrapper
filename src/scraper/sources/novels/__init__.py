"""Multi-site Novel Scraper with DuckDB tracking and Obsidian integration.

Supports: lightnovelstranslations.com, freewebnovel.com, webnovel.com, novelbin.com
Features: Parallel downloads, state tracking, Obsidian vault sync, n8n automation ready

Commands:
    add         Add a novel to track
    list        List all tracked novels
    check       Check for new chapters
    sync        Download new chapters
    move        Move chapters to Obsidian vault
    scan-obsidian  Import existing novels from Obsidian
    config      View/set configuration
    scrape      Legacy: scrape chapters directly (one-time)
"""
from scraper.sources.novels.config import Config
from scraper.sources.novels.db import Database
from scraper.sources.novels.base import NovelScraper, RateLimiter
from scraper.sources.novels.registry import SCRAPERS, extract_slug_from_url, get_scraper_for_url
from scraper.sources.novels.manager import NovelManager
from scraper.sources.novels.cli import main

__all__ = ["Config", "Database", "NovelScraper", "RateLimiter", "SCRAPERS", "extract_slug_from_url",
           "get_scraper_for_url", "NovelManager", "main"]
