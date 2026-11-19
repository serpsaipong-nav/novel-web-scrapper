import re
import time
from scraper.sources.novels.base import NovelScraper


try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    from webdriver_manager.chrome import ChromeDriverManager
    SELENIUM_AVAILABLE = True
except ImportError:
    SELENIUM_AVAILABLE = False


class WebNovelScraper(NovelScraper):
    """Scraper for webnovel.com using Playwright (site is fully JS-rendered).

    Free chapters are scraped via API interception; locked/VIP chapters return
    (None, None) and are silently skipped.
    """

    SITE = 'webnovel.com'
    BASE_URL = 'https://www.webnovel.com'

    @staticmethod
    def _sync_playwright():
        try:
            from playwright.sync_api import sync_playwright
            return sync_playwright
        except ImportError:
            raise RuntimeError(
                "Playwright is required for webnovel.com. "
                "Run: uv run playwright install chromium"
            )

    def get_chapter_list(self, novel_slug):
        """Load catalog page via Playwright, intercept API response for chapter list."""
        sync_playwright = self._sync_playwright()
        chapters = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page()
                captured = []

                def on_response(response):
                    try:
                        if response.status == 200 and response.request.resource_type in ('xhr', 'fetch'):
                            data = response.json()
                            if isinstance(data, dict) and 'volumeItems' in str(data):
                                captured.append(data)
                    except Exception:
                        pass

                page.on('response', on_response)
                page.goto(
                    f"{self.BASE_URL}/book/{novel_slug}/catalog",
                    wait_until='load', timeout=60000
                )
                # Wait for chapter data to appear (API call completes after initial load)
                try:
                    page.wait_for_function(
                        "() => document.querySelector('[class*=\"chapter\"]') !== null",
                        timeout=15000
                    )
                except Exception:
                    pass

                # Parse from intercepted API response
                for data in captured:
                    for volume in data.get('data', {}).get('volumeItems', []):
                        for ch in volume.get('chapterItems', []):
                            ch_id = str(ch.get('id', ''))
                            ch_index = ch.get('index', 0)
                            if ch_id and ch_index:
                                chapters.append({
                                    'num': ch_index,
                                    'url': f"{self.BASE_URL}/book/{novel_slug}/{ch_id}",
                                    'title': ch.get('name', f"Chapter {ch_index}"),
                                })

                # DOM fallback: look for rendered chapter links
                if not chapters:
                    try:
                        links = page.eval_on_selector_all(
                            'a[href*="/book/"]',
                            'els => els.map(e => ({href: e.href, text: e.innerText.trim()}))'
                        )
                        for link in links:
                            href = link.get('href', '')
                            text = link.get('text', '')
                            ch_match = re.search(r'/book/\d+/(\d+)', href)
                            num_match = re.search(r'[Cc]hapter\s*(\d+)', text)
                            if ch_match and num_match:
                                chapters.append({
                                    'num': int(num_match.group(1)),
                                    'url': href,
                                    'title': text or f"Chapter {num_match.group(1)}",
                                })
                    except Exception:
                        pass

                browser.close()
        except Exception as e:
            print(f"Error fetching chapter list: {e}")

        chapters.sort(key=lambda x: x['num'])
        seen: set = set()
        return [ch for ch in chapters if not (ch['num'] in seen or seen.add(ch['num']))]

    def scrape_chapter_by_url(self, url, retries=None):
        """Render chapter page via Playwright; extract from API intercept or DOM."""
        sync_playwright = self._sync_playwright()
        retries = retries or self.config.max_retries

        for attempt in range(retries):
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    page = browser.new_page()
                    captured = []

                    def on_response(response):
                        try:
                            if response.status == 200 and response.request.resource_type in ('xhr', 'fetch'):
                                data = response.json()
                                if isinstance(data, dict) and data.get('code') == 0 and 'chapterInfo' in str(data):
                                    captured.append(data)
                        except Exception:
                            pass

                    page.on('response', on_response)
                    page.goto(url, wait_until='load', timeout=60000)
                    # Wait for chapter content to render
                    try:
                        page.wait_for_selector('.cha-words, .chapter-content', timeout=15000)
                    except Exception:
                        pass

                    title = 'Chapter'
                    content = ''

                    if captured:
                        ch_info = captured[0].get('data', {}).get('chapterInfo', {})
                        title = ch_info.get('chapterName', 'Chapter')
                        content = '\n\n'.join(
                            item.get('content', '').strip()
                            for item in ch_info.get('contents', [])
                            if item.get('content', '').strip()
                        )
                    else:
                        # DOM fallback
                        try:
                            page.wait_for_selector('.cha-words, .chapter-content', timeout=15000)
                        except Exception:
                            pass

                        for sel in ['h3.cha-tit', '.chapter-title h3', 'h1']:
                            elem = page.query_selector(sel)
                            if elem:
                                title = elem.inner_text().strip()
                                break

                        for sel in ['.cha-words p', '.cha-content p', '.chapter-content p']:
                            elems = page.query_selector_all(sel)
                            if elems:
                                parts = [e.inner_text().strip() for e in elems if len(e.inner_text().strip()) > 15]
                                if parts:
                                    content = '\n\n'.join(parts)
                                    break

                    browser.close()

                    if content and len(content) > 50:
                        return title, content
                    # Locked/VIP chapter — skip silently
                    return None, None

            except Exception:
                if attempt < retries - 1:
                    time.sleep(2)

        return None, None

    def get_novel_status(self, novel_slug):
        # Meta description from catalog page is available without JS
        try:
            r = self.scraper.get(f"{self.BASE_URL}/book/{novel_slug}/catalog", timeout=30)
            if r.status_code == 200:
                m = re.search(r'<meta name="description"[^>]*content="([^"]*)"', r.text)
                if m and 'complet' in m.group(1).lower():
                    return 'completed'
        except Exception:
            pass
        return 'ongoing'
