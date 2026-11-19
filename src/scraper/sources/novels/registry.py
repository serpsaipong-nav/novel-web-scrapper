import re
from scraper.sources.novels.sites.freewebnovel import FreeWebNovelScraper
from scraper.sources.novels.sites.lightnovelstranslations import LightNovelTranslationsScraper
from scraper.sources.novels.sites.novelbin import NovelBinScraper
from scraper.sources.novels.sites.webnovel import WebNovelScraper
from scraper.sources.novels.sites.wuxiaworld import WuxiaWorldScraper


SCRAPERS = {
    'lightnovelstranslations.com': LightNovelTranslationsScraper,
    'freewebnovel.com': FreeWebNovelScraper,
    'novelbin.com': NovelBinScraper,
    'webnovel.com': WebNovelScraper,
    'wuxiaworld.com': WuxiaWorldScraper,
}


def get_scraper_for_url(url, config):
    """Get the appropriate scraper for a URL"""
    url_lower = url.lower()
    for site, scraper_class in SCRAPERS.items():
        if site in url_lower:
            return scraper_class(config), site
    return None, None


def extract_slug_from_url(url, site):
    """Extract novel slug from URL"""
    if 'lightnovelstranslations.com' in site:
        match = re.search(r'/novel/([^/?]+)', url)
        return match.group(1) if match else None
    elif 'freewebnovel.com' in site:
        slug = url.rstrip('/').split('/')[-1].replace('.html', '')
        if slug.startswith('chapter-'):
            slug = url.rstrip('/').split('/')[-2]
        return slug
    elif 'novelbin.com' in site:
        match = re.search(r'/b/([^/]+)', url)
        return match.group(1) if match else None
    elif 'wuxiaworld.com' in site:
        match = re.search(r'/novel/([^/?]+)', url)
        return match.group(1) if match else None
    elif 'webnovel.com' in site:
        # URL: https://www.webnovel.com/book/title_BOOKID[/chapter...]
        # Use the full book path (title_BOOKID) so catalog URLs resolve correctly
        match = re.search(r'/book/([^/?]+)', url)
        return match.group(1) if match else None
    return None
