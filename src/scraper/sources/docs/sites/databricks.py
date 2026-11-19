import re
import time
from urllib.parse import urlparse
from xml.etree import ElementTree
import requests
from bs4 import BeautifulSoup
from scraper.sources.docs.base import BaseSiteScraper, register_site
from scraper.sources.docs.config import Config


@register_site('databricks')
class DatabricksDocsScraper(BaseSiteScraper):
    """Scraper for docs.databricks.com using sitemap + Docusaurus HTML"""

    SITE_KEY = 'databricks'
    SITE_LABEL = 'Databricks Docs'
    BASE_URL = 'https://docs.databricks.com'

    _CLOUD_MAP = {'aws': 'aws', 'gcp': 'gcp', 'azure': 'azure'}

    def __init__(self):
        super().__init__()
        config = Config()
        config.load()
        # e.g. ["aws/en", "gcp/en"] — defaults to aws/en only
        self.paths = config.databricks_paths or ['aws/en']

    def base_tags(self, page):
        """Tags: clippings + databricks (no generic 'documentation' tag)."""
        return ['clippings', 'databricks']

    def extra_tags(self, page):
        """Add cloud-platform tag (aws/gcp/azure) derived from the slug prefix."""
        slug = page.get('slug', '')
        cloud = slug.split('/')[0].lower() if slug else ''
        return [self._CLOUD_MAP[cloud]] if cloud in self._CLOUD_MAP else []

    def slug_to_file_parts(self, slug):
        """Strip the language component so paths are cloud/category/page, not cloud/en/category/page."""
        parts = slug.split('/')
        # aws/en/category/page  →  aws/category/page
        if len(parts) >= 2 and parts[1] == 'en':
            parts = [parts[0]] + parts[2:]
        return parts

    def _parse_sitemap_urls(self, root, ns):
        """Parse <url> entries from a sitemap XML"""
        pages = []
        for url_elem in root.findall('sm:url', ns):
            loc = url_elem.find('sm:loc', ns)
            if loc is None or not loc.text:
                continue
            url = loc.text.strip()
            slug = urlparse(url).path.strip('/')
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
        """Discover Databricks docs pages via per-path sitemaps"""
        print(f"Discovering Databricks documentation pages (paths: {self.paths})...")

        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        all_pages = []

        for path in self.paths:
            path = path.strip('/')
            sitemap_url = f'{self.BASE_URL}/{path}/sitemap.xml'
            print(f"  Fetching: {sitemap_url}")
            try:
                resp = self.session.get(sitemap_url, timeout=30)
                resp.raise_for_status()
                root = ElementTree.fromstring(resp.content)

                # Check if it's a sitemap index (has <sitemap> children)
                child_sitemaps = root.findall('sm:sitemap', ns)
                if child_sitemaps:
                    for sitemap in child_sitemaps:
                        loc = sitemap.find('sm:loc', ns)
                        if loc is None or not loc.text:
                            continue
                        child_url = loc.text.strip()
                        print(f"    Fetching child: {child_url}")
                        try:
                            child_resp = self.session.get(child_url, timeout=30)
                            child_resp.raise_for_status()
                            child_root = ElementTree.fromstring(child_resp.content)
                            pages = self._parse_sitemap_urls(child_root, ns)
                            print(f"      Found {len(pages)} pages")
                            all_pages.extend(pages)
                        except Exception as e:
                            print(f"      Error: {e}")
                else:
                    pages = self._parse_sitemap_urls(root, ns)
                    print(f"    Found {len(pages)} pages")
                    all_pages.extend(pages)

            except Exception as e:
                print(f"    Error fetching {sitemap_url}: {e}")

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
        """Fetch a Databricks docs page and extract content as markdown"""
        for attempt in range(retries):
            try:
                resp = self.session.get(url, timeout=30)
                resp.raise_for_status()

                soup = BeautifulSoup(resp.text, 'lxml')

                # Extract title from first h1, fall back to og:title / <title>
                title = None
                h1 = soup.find('h1')
                if h1:
                    title = h1.get_text(strip=True)
                if not title:
                    og = soup.find('meta', property='og:title')
                    if og:
                        title = og.get('content', '').strip()
                if not title:
                    title_tag = soup.find('title')
                    if title_tag:
                        # Docusaurus titles are like "Page Title | Databricks"
                        title = title_tag.get_text(strip=True).split('|')[0].strip()
                if not title:
                    title = slug.split('/')[-1]

                # Find main article content (Docusaurus uses <article> inside <main>)
                article = (
                    soup.find('article') or
                    soup.find('main') or
                    soup.find(class_=re.compile(r'docMainContainer|markdown', re.I))
                )

                if not article:
                    article = soup.find('body')
                    if article:
                        for tag in article.find_all(['nav', 'header', 'footer',
                                                     'aside', 'script', 'style']):
                            tag.decompose()

                if not article:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'No content element found at {url}',
                    }

                # Strip Docusaurus navigation chrome
                for tag in article.find_all(['nav', 'footer', 'aside',
                                             'script', 'style', 'noscript']):
                    tag.decompose()

                for cls_pattern in [
                    'theme-doc-toc', 'pagination-nav', 'breadcrumbs',
                    'theme-last-updated', 'docusaurus-mt-lg', 'col--3',
                ]:
                    for el in article.find_all(class_=re.compile(cls_pattern, re.I)):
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
                    return {'error': True, 'reason': 'parse_error',
                            'detail': f'{type(e).__name__}: {e}'}

        return {'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted'}
