import re
import time
from urllib.parse import urlparse
from xml.etree import ElementTree
import requests
from bs4 import BeautifulSoup
from scraper.sources.docs.base import BaseSiteScraper, register_site


@register_site('soda')
class SodaScraper(BaseSiteScraper):
    """Scraper for docs.soda.io using sitemap + HTML scraping"""

    SITE_KEY = 'soda'
    SITE_LABEL = 'Soda'
    BASE_URL = 'https://docs.soda.io'

    def discover_pages(self):
        """Discover all Soda documentation pages via sitemap"""
        print(f"Discovering Soda documentation pages...")

        # Fetch sitemap index
        sitemap_url = f'{self.BASE_URL}/sitemap.xml'
        print(f"  Fetching sitemap index: {sitemap_url}")

        try:
            resp = self.session.get(sitemap_url, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as e:
            print(f"  Error fetching sitemap: {e}")
            return []

        # Parse sitemap index to find child sitemaps
        root = ElementTree.fromstring(resp.content)
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}

        child_sitemaps = []
        for sitemap in root.findall('sm:sitemap', ns):
            loc = sitemap.find('sm:loc', ns)
            if loc is not None and loc.text:
                child_sitemaps.append(loc.text)

        if not child_sitemaps:
            # Maybe it's a direct sitemap with <url> entries
            urls = self._parse_sitemap_urls(root, ns)
            if urls:
                print(f"  Found {len(urls)} pages directly in sitemap")
                return urls
            print("  No child sitemaps or URLs found")
            return []

        print(f"  Found {len(child_sitemaps)} child sitemaps")

        # Fetch each child sitemap
        all_pages = []
        for child_url in child_sitemaps:
            print(f"  Fetching: {child_url}")
            try:
                resp = self.session.get(child_url, timeout=30)
                resp.raise_for_status()
                child_root = ElementTree.fromstring(resp.content)
                pages = self._parse_sitemap_urls(child_root, ns)
                print(f"    Found {len(pages)} pages")
                all_pages.extend(pages)
            except Exception as e:
                print(f"    Error: {e}")

        # Deduplicate
        seen = set()
        unique_pages = []
        for page in all_pages:
            if page['slug'] not in seen:
                seen.add(page['slug'])
                unique_pages.append(page)

        print(f"  Total unique pages discovered: {len(unique_pages)}")
        return unique_pages

    def _parse_sitemap_urls(self, root, ns):
        """Parse <url> entries from a sitemap XML"""
        pages = []
        for url_elem in root.findall('sm:url', ns):
            loc = url_elem.find('sm:loc', ns)
            if loc is not None and loc.text:
                url = loc.text.strip()
                parsed = urlparse(url)
                slug = parsed.path.strip('/')
                if not slug:
                    slug = 'index'

                # Derive parent_path
                parts = slug.split('/')
                parent_path = '/'.join(parts[:-1]) if len(parts) > 1 else ''

                pages.append({
                    'slug': slug,
                    'url': url,
                    'title': None,  # Will be extracted during scraping
                    'parent_path': parent_path,
                })
        return pages

    def fetch_page_content(self, url, slug, retries=3):
        """Fetch a Soda doc page and extract content as markdown"""
        for attempt in range(retries):
            try:
                resp = self.session.get(url, timeout=30)
                resp.raise_for_status()

                soup = BeautifulSoup(resp.text, 'lxml')

                # Extract title
                title = None
                og_title = soup.find('meta', property='og:title')
                if og_title:
                    title = og_title.get('content', '').strip()
                if not title:
                    h1 = soup.find('h1')
                    title = h1.get_text(strip=True) if h1 else None
                if not title:
                    title_tag = soup.find('title')
                    title = title_tag.get_text(strip=True) if title_tag else slug

                # Extract main content (GitBook structure)
                article = (
                    soup.find('article') or
                    soup.find('main') or
                    soup.find('div', class_=re.compile(r'page-body|content|markdown', re.I)) or
                    soup.find('div', role='main')
                )

                if not article:
                    article = soup.find('body')
                    if article:
                        for tag in article.find_all(['nav', 'footer', 'header', 'aside', 'script', 'style']):
                            tag.decompose()

                if not article:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'No content element found at {url}',
                    }

                content = self._html_to_markdown(str(article))

                if not content or len(content) < 20:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'Content too short ({len(content) if content else 0} chars) for {slug}',
                    }

                return {
                    'title': title,
                    'content': content,
                }

            except requests.exceptions.HTTPError as e:
                status_code = e.response.status_code if e.response is not None else 0
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {
                        'error': True,
                        'reason': f'http_{status_code}',
                        'detail': str(e),
                    }

            except requests.exceptions.RequestException as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {
                        'error': True,
                        'reason': 'request_error',
                        'detail': str(e),
                    }

            except Exception as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {
                        'error': True,
                        'reason': 'parse_error',
                        'detail': f'{type(e).__name__}: {e}',
                    }

        return {'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted'}
