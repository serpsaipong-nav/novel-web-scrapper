"""Medium Blog Scraper - Scrapes Medium blog posts to Obsidian markdown.

Fetches blog post URLs and content from Medium RSS feeds (no browser required).
Saves as Obsidian markdown with tags: clippings, medium.

Commands:
    add-user    Add a Medium username to track
    remove-user Remove a tracked Medium username
    discover    Fetch RSS feed and add new posts to database
    scrape      Convert pending posts to markdown files
    list        List blog posts by status
    status      Show summary statistics
    move        Move downloaded posts to Obsidian vault
    retry       Reset failed posts to pending
    config      View/set configuration
"""
from scraper.sources.medium.config import Config
from scraper.sources.medium.db import MediumDatabase
from scraper.sources.medium.client import MediumScraper
from scraper.sources.medium.manager import MediumManager
from scraper.sources.medium.cli import main

__all__ = ['Config', 'MediumDatabase', 'MediumScraper', 'MediumManager', 'main']
