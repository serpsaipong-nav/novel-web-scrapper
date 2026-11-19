import re
import json
import time
import requests
from bs4 import BeautifulSoup
from scraper.sources.docs.base import BaseSiteScraper, register_site


@register_site('snowflake')
class SnowflakeScraper(BaseSiteScraper):
    """Scraper for docs.snowflake.com using Next.js JSON endpoints"""

    SITE_KEY = 'snowflake'
    SITE_LABEL = 'Snowflake'
    BASE_URL = 'https://docs.snowflake.com'

    # Top-level documentation sections to crawl
    SECTION_ROOTS = [
        'user-guide-getting-started',
        'guides',
        'developer',
        'reference',
        'release-notes/overview',
        'tutorials',
    ]

    def __init__(self):
        super().__init__()
        self._build_id = None

    def _get_build_id(self, force_refresh=False):
        """Extract Next.js buildId from the homepage"""
        if self._build_id and not force_refresh:
            return self._build_id

        try:
            resp = self.session.get(f'{self.BASE_URL}/en/', timeout=30)
            resp.raise_for_status()

            # Look for __NEXT_DATA__ script tag
            soup = BeautifulSoup(resp.text, 'lxml')
            script = soup.find('script', id='__NEXT_DATA__')
            if script and script.string:
                data = json.loads(script.string)
                self._build_id = data.get('buildId')
                if self._build_id:
                    return self._build_id

            # Fallback: regex search
            match = re.search(r'"buildId"\s*:\s*"([^"]+)"', resp.text)
            if match:
                self._build_id = match.group(1)
                return self._build_id

            raise RuntimeError("Could not extract buildId from Snowflake docs homepage")
        except requests.RequestException as e:
            raise RuntimeError(f"Failed to fetch Snowflake docs homepage: {e}")

    def _fetch_section_json(self, section_path, retries=3):
        """Fetch the Next.js JSON for a section path"""
        build_id = self._get_build_id()

        for attempt in range(retries):
            url = f'{self.BASE_URL}/_next/data/{build_id}/en/{section_path}.json'
            try:
                resp = self.session.get(url, timeout=30)
                if resp.status_code == 404 and attempt == 0:
                    # buildId may have rotated, refresh and retry
                    build_id = self._get_build_id(force_refresh=True)
                    continue
                resp.raise_for_status()
                return resp.json()
            except requests.RequestException as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    print(f"  Warning: Failed to fetch section {section_path}: {e}")
                    return None
        return None

    def _walk_tree(self, node, pages, parent_path=''):
        """Recursively walk the page tree and collect page nodes"""
        if not isinstance(node, dict):
            return

        node_type = node.get('type', '')
        href = node.get('href', '')
        title = node.get('label', '') or node.get('title', '')

        if node_type == 'page' and href:
            # href is like "/en/user-guide/snowflake-horizon" — extract slug
            slug = href.lstrip('/')
            # Remove leading "en/" prefix for the slug
            if slug.startswith('en/'):
                slug = slug[3:]
            url = f'{self.BASE_URL}{href}'
            pages.append({
                'slug': slug,
                'url': url,
                'title': title,
                'parent_path': parent_path,
            })
            next_parent = slug
        else:
            next_parent = parent_path

        # Walk children
        children = node.get('children', [])
        if isinstance(children, list):
            for child in children:
                self._walk_tree(child, pages, next_parent)

    def discover_pages(self):
        """Discover all Snowflake documentation pages via Next.js JSON endpoints"""
        print(f"Discovering Snowflake documentation pages...")
        print(f"  Extracting buildId...")
        build_id = self._get_build_id()
        print(f"  buildId: {build_id}")

        all_pages = []

        for section in self.SECTION_ROOTS:
            print(f"  Fetching section: {section}...")
            data = self._fetch_section_json(section)
            if not data:
                continue

            page_props = data.get('pageProps', {})

            # Walk the tree structure
            tree = page_props.get('tree', {})
            if tree:
                section_pages = []
                self._walk_tree(tree, section_pages)
                print(f"    Found {len(section_pages)} pages in {section}")
                all_pages.extend(section_pages)

            # The section root page is typically already in the tree as the first child
            # No need to add it separately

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
        """Fetch a Snowflake doc page content via Next.js JSON endpoint"""
        try:
            data = self._fetch_section_json(slug, retries=retries)
            if not data:
                return {
                    'error': True,
                    'reason': 'fetch_failed',
                    'detail': f'Failed to fetch JSON for {slug}',
                }

            page_props = data.get('pageProps') or {}
            title = page_props.get('title', '')
            content_html = page_props.get('content', '')

            if not content_html:
                # Try fetching as regular HTML page
                return self._fetch_page_html(url, retries)

            # Convert HTML content to markdown
            content = self._html_to_markdown(content_html)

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

        except Exception as e:
            return {
                'error': True,
                'reason': 'parse_error',
                'detail': f'{type(e).__name__}: {e}',
            }

    def _fetch_page_html(self, url, retries=3):
        """Fallback: fetch page as HTML and extract content"""
        for attempt in range(retries):
            try:
                resp = self.session.get(url, timeout=30)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, 'lxml')

                title = None
                og_title = soup.find('meta', property='og:title')
                if og_title:
                    title = og_title.get('content', '').strip()
                if not title:
                    title_tag = soup.find('title')
                    title = title_tag.get_text(strip=True) if title_tag else None

                article = (
                    soup.find('article') or
                    soup.find('main') or
                    soup.find('div', class_=re.compile(r'content', re.I)) or
                    soup.find('div', role='main')
                )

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
                        'detail': f'Content too short for {url}',
                    }

                return {'title': title, 'content': content}

            except requests.RequestException as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return {
                        'error': True,
                        'reason': f'http_error',
                        'detail': str(e),
                    }
        return {'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted'}
