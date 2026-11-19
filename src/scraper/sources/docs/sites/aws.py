import re
import time
from urllib.parse import urlparse
from xml.etree import ElementTree
import requests
from bs4 import BeautifulSoup
from scraper.sources.docs.base import BaseSiteScraper, register_site
from scraper.sources.docs.config import Config


@register_site('aws')
class AWSScraper(BaseSiteScraper):
    """Scraper for docs.aws.amazon.com using sitemap + HTML scraping"""

    SITE_KEY = 'aws'
    SITE_LABEL = 'AWS'
    BASE_URL = 'https://docs.aws.amazon.com'
    SITEMAP_INDEX = 'https://docs.aws.amazon.com/sitemap_index.xml'

    # Regex: locale prefix like "de", "fr", "de_de", "ja_jp", "zh_cn", etc.
    _LOCALE_RE = re.compile(r'^[a-z]{2}(_[a-z]{2})?$')

    def __init__(self):
        super().__init__()
        config = Config()
        config.load()
        self.paths = config.aws_paths  # List of path prefixes to filter

    def _is_localized_url(self, url):
        """Return True if the URL starts with a locale prefix (e.g. /de_de/, /ja_jp/)"""
        path = urlparse(url).path.strip('/')
        first = path.split('/')[0].lower() if path else ''
        return bool(self._LOCALE_RE.match(first))

    def _is_english_url(self, url):
        """Return False for non-English pages (language-prefixed paths)"""
        return not self._is_localized_url(url)

    def _parse_sitemap_urls(self, root, ns):
        """Parse <url> entries from a sitemap XML, English only"""
        pages = []
        for url_elem in root.findall('sm:url', ns):
            loc = url_elem.find('sm:loc', ns)
            if loc is None or not loc.text:
                continue
            url = loc.text.strip()
            if not self._is_english_url(url):
                continue
            slug = urlparse(url).path.strip('/')
            if slug.endswith('.html'):
                slug = slug[:-5]
            if not slug:
                slug = 'index'
            parts = slug.split('/')
            parent_path = '/'.join(parts[:-1]) if len(parts) > 1 else ''
            pages.append({
                'slug': slug,
                'url': url,
                'title': None,
                'parent_path': parent_path,
            })
        return pages

    def discover_pages(self):
        """Discover AWS docs pages via sitemap index, filtered by aws_paths config"""
        print(f"Discovering AWS documentation pages...")

        if not self.paths:
            print("  Warning: aws_paths is empty — this will discover ALL AWS docs (100k+ pages).")
            print("  Set aws_paths in config.local.toml to limit to specific services.")
            print("  Example: aws_paths = [\"AmazonS3/latest/userguide\", \"lambda/latest/dg\"]")

        print(f"  Fetching sitemap index...")
        try:
            resp = self.session.get(self.SITEMAP_INDEX, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"  Error fetching sitemap index: {e}")
            return []

        root = ElementTree.fromstring(resp.content)
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}

        all_sitemaps = [
            loc.text.strip()
            for sitemap in root.findall('sm:sitemap', ns)
            for loc in [sitemap.find('sm:loc', ns)]
            if loc is not None and loc.text
        ]
        print(f"  Found {len(all_sitemaps)} service sitemaps")

        # Always skip localized sitemaps (non-English)
        all_sitemaps = [sm for sm in all_sitemaps if not self._is_localized_url(sm)]

        # Filter by configured paths if provided
        if self.paths:
            filtered = [
                sm for sm in all_sitemaps
                if any(p.strip('/').lower() in sm.lower() for p in self.paths)
            ]
            print(f"  Filtered to {len(filtered)} sitemaps matching aws_paths")
            all_sitemaps = filtered

        if not all_sitemaps:
            print("  No matching sitemaps found. Check your aws_paths config.")
            return []

        # Fetch each service sitemap
        all_pages = []
        for sm_url in all_sitemaps:
            print(f"  Fetching: {sm_url}")
            try:
                resp = self.session.get(sm_url, timeout=30)
                resp.raise_for_status()
                child_root = ElementTree.fromstring(resp.content)
                pages = self._parse_sitemap_urls(child_root, ns)
                print(f"    Found {len(pages)} English pages")
                all_pages.extend(pages)
            except Exception as e:
                print(f"    Error: {e}")

        # Deduplicate by slug
        seen = set()
        unique_pages = []
        for page in all_pages:
            if page['slug'] not in seen:
                seen.add(page['slug'])
                unique_pages.append(page)

        print(f"  Total unique pages discovered: {len(unique_pages)}")
        return unique_pages

    def fetch_page_content(self, url, slug, retries=3):
        """Fetch an AWS docs page and extract content as markdown"""
        for attempt in range(retries):
            try:
                resp = self.session.get(url, timeout=30)
                resp.raise_for_status()

                soup = BeautifulSoup(resp.text, 'lxml')

                # Extract title: prefer h1.topictitle, fall back to meta/title tag
                title = None
                h1 = soup.find('h1', class_='topictitle')
                if h1:
                    title = h1.get_text(strip=True)
                if not title:
                    og = soup.find('meta', attrs={'name': 'description'})
                    meta_title = soup.find('meta', property='og:title')
                    if meta_title:
                        title = meta_title.get('content', '').strip()
                if not title:
                    title_tag = soup.find('title')
                    title = title_tag.get_text(strip=True) if title_tag else slug.split('/')[-1]

                # Find main content area
                article = (
                    soup.find(id='main-col-body') or
                    soup.find(id='main-content') or
                    soup.find(id='main-column') or
                    soup.find('main') or
                    soup.find('article')
                )

                if not article:
                    article = soup.find('body')
                    if article:
                        for tag in article.find_all(['nav', 'header', 'aside', 'script', 'style']):
                            tag.decompose()

                if not article:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'No content element found at {url}',
                    }

                # Strip AWS-specific navigation/chrome elements
                for el_id in ['guide-toc', 'breadcrumbs', 'page-toc-src',
                               'left-column', 'right-column', 'doc-history-btn',
                               'feedback-section', 'quick-feedback']:
                    el = article.find(id=el_id)
                    if el:
                        el.decompose()

                for cls in ['page-toc-container', 'prev-next', 'doc-history',
                            'awsdocs-filter-selector', 'awsdocs-language-banner']:
                    for el in article.find_all(class_=cls):
                        el.decompose()

                content = self._html_to_markdown(str(article))

                if not content or len(content) < 20:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'Content too short ({len(content) if content else 0} chars) for {slug}',
                    }

                return {'title': title, 'content': content}

            except requests.exceptions.HTTPError as e:
                status_code = e.response.status_code if e.response is not None else 0
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {'error': True, 'reason': f'http_{status_code}', 'detail': str(e)}

            except requests.exceptions.RequestException as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {'error': True, 'reason': 'request_error', 'detail': str(e)}

            except Exception as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {'error': True, 'reason': 'parse_error', 'detail': f'{type(e).__name__}: {e}'}

        return {'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted'}
