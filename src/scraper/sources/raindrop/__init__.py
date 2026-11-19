"""Raindrop.io Bookmark Scraper - Scrapes bookmarked web pages to Obsidian markdown.

Fetches bookmarks from Raindrop.io API, scrapes page content, and saves as
Obsidian markdown with tags: clippings, raindrop (plus user's Raindrop tags).
Medium URLs can be routed to the Medium scraper instead of being scraped directly.

Commands:
    discover    Fetch bookmarks from Raindrop.io API
    scrape      Download pending bookmarks as markdown
    list        List bookmarks by status
    status      Show summary statistics
    move        Move downloaded bookmarks to Obsidian vault
    retry       Reset failed bookmarks to pending
    fix         Show detailed failure report for LLM consumption
    config      View/set configuration
"""
from scraper.sources.raindrop.config import Config
from scraper.sources.raindrop.db import RaindropDatabase
from scraper.sources.raindrop.client import RaindropScraper
from scraper.sources.raindrop.manager import RaindropManager
from scraper.sources.raindrop.cli import main

__all__ = ['Config', 'RaindropDatabase', 'RaindropScraper', 'RaindropManager', 'main']
