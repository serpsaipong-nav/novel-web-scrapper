import re
import time
from bs4 import BeautifulSoup
from scraper.sources.novels.base import NovelScraper


class WuxiaWorldScraper(NovelScraper):
    """Scraper for wuxiaworld.com (server-rendered Next.js).

    Paid chapters render as short "(Teaser)" previews; those return (None, None).
    """

    SITE = 'wuxiaworld.com'
    BASE_URL = 'https://www.wuxiaworld.com'

    def get_chapter_list(self, novel_slug):
        try:
            response = self.scraper.get(f"{self.BASE_URL}/novel/{novel_slug}", timeout=30)
            response.raise_for_status()
        except Exception as e:
            print(f"Error fetching chapter list: {e}")
            return []

        # Chapter slugs follow "<prefix>-chapter-N"; the novel page exposes the latest one
        m = re.search(r'"latestChapter":\{[^}]*?"slug":"([^"]+?)-chapter-(\d+)"', response.text)
        if not m:
            return []
        prefix, latest = m.group(1), int(m.group(2))
        url_for = lambda n: f"{self.BASE_URL}/novel/{novel_slug}/{prefix}-chapter-{n}"

        # Free chapters form a prefix; binary-search the last free one so sync
        # doesn't try (and fail) every paid teaser on each run
        def is_free(n):
            try:
                r = self.scraper.get(url_for(n), timeout=30)
                h = BeautifulSoup(r.text, 'html.parser').select_one('h4, h1')
                return r.ok and h is not None and 'teaser' not in h.get_text().lower()
            except Exception:
                return False

        if not is_free(latest):
            lo, hi = 0, latest
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if is_free(mid):
                    lo = mid
                else:
                    hi = mid
            latest = lo
        return [
            {'num': n, 'url': url_for(n), 'title': f"Chapter {n}"}
            for n in range(1, latest + 1)
        ]

    def scrape_chapter_by_url(self, url, retries=None):
        retries = retries or self.config.max_retries
        for attempt in range(retries):
            try:
                response = self.scraper.get(url, timeout=30)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, 'html.parser')

                title_elem = soup.select_one('h4, h1')
                title = title_elem.get_text(strip=True) if title_elem else 'Chapter'
                if 'teaser' in title.lower():
                    return None, None  # paid chapter

                body = soup.select_one('.chapter-content')
                if not body:
                    raise ValueError("No content found")
                for btn in body.select('span[aria-hidden="true"]'):
                    btn.decompose()  # inline comment-count badges
                paragraphs = [p.get_text(strip=True) for p in body.find_all('p')]
                content = '\n\n'.join(p for p in paragraphs if p)
                if len(content) > 50:
                    return title, content
            except Exception:
                if attempt < retries - 1:
                    time.sleep(3)
        return None, None
