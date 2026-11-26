import re
import time
from bs4 import BeautifulSoup
from scraper.sources.novels.base import NovelScraper


class LightNovelTranslationsScraper(NovelScraper):
    """Scraper for lightnovelstranslations.com"""

    SITE = 'lightnovelstranslations.com'
    BASE_URL = 'https://lightnovelstranslations.com'

    def get_chapter_list(self, novel_slug):
        """Fetch all chapter URLs from the table of contents page"""
        toc_url = f"{self.BASE_URL}/novel/{novel_slug}/?tab=table_contents"

        try:
            response = self.scraper.get(toc_url, timeout=30)
            if response.status_code == 200:
                soup = BeautifulSoup(response.content, 'html.parser')

                chapters = []
                links = soup.find_all('a', href=True)

                for link in links:
                    href = link.get('href', '')
                    if f'/novel/{novel_slug}/' in href and 'tab=' not in href:
                        text = link.get_text(strip=True)
                        if not text:
                            continue

                        chapter_num = None
                        match = re.search(r'Chapter\s*(\d+)', text, re.IGNORECASE)
                        if match:
                            chapter_num = int(match.group(1))
                        else:
                            url_match = re.search(r'chapter-?(\d+)', href, re.IGNORECASE)
                            if url_match:
                                chapter_num = int(url_match.group(1))

                        if chapter_num is not None:
                            chapters.append({
                                'num': chapter_num,
                                'url': href,
                                'title': link.get('title', text) or text
                            })

                # Remove duplicates
                seen = set()
                unique = []
                for ch in chapters:
                    if ch['num'] not in seen:
                        seen.add(ch['num'])
                        unique.append(ch)

                unique.sort(key=lambda x: x['num'])
                return unique
        except Exception as e:
            print(f"Error fetching chapter list: {e}")

        return []

    def scrape_chapter_by_url(self, url, retries=None):
        """Scrape a single chapter by URL"""
        retries = retries or self.config.max_retries

        for attempt in range(retries):
            try:
                response = self.scraper.get(url, timeout=30)

                if response.status_code == 200:
                    soup = BeautifulSoup(response.content, 'html.parser')

                    # Get title
                    title = "Chapter"
                    for selector in ["h2", "h1.entry-title", ".entry-title", "h1"]:
                        elem = soup.select_one(selector)
                        if elem and elem.get_text(strip=True):
                            title = elem.get_text(strip=True)
                            break

                    # Get content
                    content = ""
                    for selector in [".text_story", ".entry-content", ".post-content", ".chapter-content", "article"]:
                        elem = soup.select_one(selector)
                        if elem:
                            paragraphs = elem.find_all('p')
                            if paragraphs:
                                parts = []
                                # .text_story holds only the story, so short lines belong to it
                                min_length = 0 if selector == ".text_story" else 15
                                for p in paragraphs:
                                    text = p.get_text(strip=True)
                                    if len(text) > min_length:
                                        skip = ['prev chapter', 'next chapter', 'translator:',
                                                'editor:', 'patreon', 'kofi', 'adsbygoogle',
                                                'bookmark', 'comment', 'report', 'login']
                                        if not any(s in text.lower() for s in skip):
                                            parts.append(text)
                                if parts:
                                    content = '\n\n'.join(parts)
                                    break

                    if content and len(content) > 50:
                        return title, content

                elif response.status_code == 404:
                    return None, None

            except Exception as e:
                if attempt < retries - 1:
                    time.sleep(2)

        return None, None

    def get_novel_status(self, novel_slug):
        """Check novel status from the page"""
        url = f"{self.BASE_URL}/novel/{novel_slug}/"
        try:
            response = self.scraper.get(url, timeout=30)
            if response.status_code == 200:
                soup = BeautifulSoup(response.content, 'html.parser')
                text = soup.get_text().lower()
                if 'completed' in text or 'complete' in text:
                    return 'completed'
                if 'hiatus' in text:
                    return 'hiatus'
        except Exception:
            pass
        return 'ongoing'
