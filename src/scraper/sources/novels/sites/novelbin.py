import re
import time
from bs4 import BeautifulSoup
from scraper.sources.novels.base import NovelScraper


class NovelBinScraper(NovelScraper):
    """Scraper for novelbin.com"""

    SITE = 'novelbin.com'
    BASE_URL = 'https://novelbin.com'

    def get_chapter_list(self, novel_slug):
        """Fetch chapter list from AJAX endpoint"""
        ajax_url = f"{self.BASE_URL}/ajax/chapter-archive?novelId={novel_slug}"

        try:
            response = self.scraper.get(ajax_url, timeout=30)
            if response.status_code == 200:
                soup = BeautifulSoup(response.content, 'html.parser')
                links = soup.select('a[href*="chapter"]')

                chapters = []
                for link in links:
                    href = link.get('href', '')
                    # novelbin moved the chapter label from the link text into the
                    # title attribute; fall back to text, then to the href slug.
                    text = link.get_text(strip=True) or link.get('title', '').strip()
                    match = re.search(r'Chapter\s+(\d+)', text, re.IGNORECASE)
                    if not match:
                        match = re.search(r'/chapter-(\d+)', href, re.IGNORECASE)
                    if match:
                        chapters.append({
                            'num': int(match.group(1)),
                            'url': href,
                            'title': text or f"Chapter {match.group(1)}"
                        })

                chapters.sort(key=lambda x: x['num'])
                return chapters
            print(f"Chapter list HTTP {response.status_code}: {ajax_url}")
        except Exception as e:
            print(f"Chapter list request failed ({type(e).__name__}): {e}")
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
                    for selector in [".chr-title", "h2 a.chr-title", "h1"]:
                        elem = soup.select_one(selector)
                        if elem and elem.get_text(strip=True):
                            title = elem.get_text(strip=True)
                            break

                    content = ""
                    for selector in ["#chr-content", ".chr-c", "#chapter-content"]:
                        elem = soup.select_one(selector)
                        if elem:
                            parts = []
                            for p in elem.find_all('p'):
                                text = p.get_text(strip=True)
                                if len(text) > 15:
                                    skip = ['prev', 'next', 'comment', 'novelbin']
                                    if not any(s in text.lower()[:50] for s in skip):
                                        parts.append(text)
                            if parts:
                                content = '\n\n'.join(parts)
                                break

                    if content and len(content) > 50:
                        return title, content

                elif response.status_code == 404:
                    return None, None

            except Exception:
                if attempt < retries - 1:
                    time.sleep(3)

        return None, None
