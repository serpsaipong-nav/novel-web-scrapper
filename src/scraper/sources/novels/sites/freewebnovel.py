import re
import time
from bs4 import BeautifulSoup
from scraper.sources.novels.base import NovelScraper


class FreeWebNovelScraper(NovelScraper):
    """Scraper for freewebnovel.com"""

    SITE = 'freewebnovel.com'
    BASE_URL = 'https://freewebnovel.com'

    def get_chapter_list(self, novel_slug):
        """Generate chapter list (sequential URLs)"""
        # FreeWebNovel uses sequential chapters, we need to find the max
        # Try to get from the novel page
        url = f"{self.BASE_URL}/novel/{novel_slug}"
        try:
            response = self.scraper.get(url, timeout=30)
            if response.status_code == 200:
                soup = BeautifulSoup(response.content, 'html.parser')
                links = soup.find_all('a', href=True)
                max_chapter = 0
                for link in links:
                    href = link.get('href', '')
                    match = re.search(r'chapter-(\d+)', href)
                    if match:
                        max_chapter = max(max_chapter, int(match.group(1)))

                if max_chapter > 0:
                    return [{'num': i, 'url': f"{self.BASE_URL}/novel/{novel_slug}/chapter-{i}",
                             'title': f"Chapter {i}"} for i in range(1, max_chapter + 1)]
        except Exception:
            pass
        return []

    def scrape_chapter_by_url(self, url, retries=None):
        """Scrape a single chapter"""
        retries = retries or self.config.max_retries

        for attempt in range(retries):
            try:
                response = self.scraper.get(url, timeout=30)

                if response.status_code == 200:
                    soup = BeautifulSoup(response.content, 'html.parser')

                    title = "Chapter"
                    elem = (soup.select_one('span.chapter, .chapter-title')
                            or soup.select_one('h1.tit, h1'))
                    if elem:
                        title = elem.get_text(strip=True)

                    parts = []
                    # Only the article body; the page also has <p> tags for comment rules etc.
                    # Short lines are story there; on the whole page they are navigation.
                    article = soup.select_one('#article')
                    min_length = 0 if article else 15
                    for p in (article or soup).find_all('p'):
                        text = p.get_text(strip=True)
                        if len(text) > min_length:
                            skip = ['prev chapter', 'next chapter', 'freewebnovel.com',
                                    'report chapter', 'tap the screen', 'log in', 'likeloading']
                            if not any(s in text.lower() for s in skip):
                                parts.append(text)

                    if parts:
                        content = '\n\n'.join(parts)
                        if len(content) > 100:
                            return title, content

                elif response.status_code == 404:
                    return None, None

            except Exception:
                if attempt < retries - 1:
                    time.sleep(2)

        return None, None
