"""Databricks Blog Scraper - Scrapes all Databricks blog posts to Obsidian markdown.

Fetches blog post URLs from sitemap XML, then downloads content via Gatsby
page-data JSON endpoints (no browser required). Saves as Obsidian markdown
with tags: clipping, databricks.

Commands:
    discover    Fetch sitemap and add new posts to database
    scrape      Download pending blog posts
    list        List blog posts by status
    status      Show summary statistics
    move        Move downloaded posts to Obsidian vault
    retry       Reset failed posts to pending
    config      View/set configuration
"""
from scraper.sources.blogs.config import Config
from scraper.sources.blogs.db import BlogDatabase
from scraper.sources.blogs.client import DatabricksBlogScraper
from scraper.sources.blogs.manager import BlogManager
from scraper.sources.blogs.cli import main

__all__ = ['Config', 'BlogDatabase', 'DatabricksBlogScraper', 'BlogManager', 'main']
