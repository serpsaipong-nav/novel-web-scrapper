import re
import json
import time
from scraper.core.markdown import HtmlToMarkdownMixin
from scraper.core.http import make_session
from xml.etree import ElementTree
import requests


class DatabricksBlogScraper(HtmlToMarkdownMixin):
    """Handles sitemap parsing and blog content extraction via Gatsby page-data JSON.

    Databricks blog is a Gatsby site backed by Drupal CMS. Each blog post has a
    static JSON endpoint at a predictable path that contains the full article data
    (title, author, body HTML, categories, etc.) - no browser needed.

    Two URL patterns exist:
      New:    /blog/{slug}          -> /en-blog-assets/page-data/blog/{slug}/page-data.json
      Legacy: /blog/YYYY/MM/DD/X.html -> /blog-legacy-assets/page-data/blog/YYYY/MM/DD/X.html/page-data.json
    """

    SITEMAP_INDEX_URL = 'https://www.databricks.com/webshared/sitemaps/sitemap-index.xml'
    BLOG_URL_PREFIX = 'https://www.databricks.com/blog/'
    BASE_URL = 'https://www.databricks.com'

    # Page-data JSON path templates
    NEW_PAGE_DATA = '/en-blog-assets/page-data/blog/{path}/page-data.json'
    LEGACY_PAGE_DATA = '/blog-legacy-assets/page-data/blog/{path}/page-data.json'

    # Sitemap index entries that contain English blog posts
    BLOG_SITEMAP_KEYWORDS = ['en-blog-assets', 'blog-legacy-assets']

    def __init__(self):
        self.session = make_session()

    # -------------------------------------------------------------------------
    # Sitemap discovery
    # -------------------------------------------------------------------------

    def fetch_sitemap_urls(self):
        """Fetch all blog post URLs from Databricks sitemaps.

        Walks: sitemap-index.xml -> blog sitemap indexes -> sitemap-0.xml files
        """
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        all_urls = []

        print("  Fetching sitemap index...")
        top_sitemaps = self._fetch_sitemap_entries(self.SITEMAP_INDEX_URL, ns)
        if not top_sitemaps:
            return []

        blog_indexes = [u for u in top_sitemaps
                        if any(kw in u for kw in self.BLOG_SITEMAP_KEYWORDS)]
        print(f"  Found {len(blog_indexes)} blog sitemap indexes")

        for index_url in blog_indexes:
            print(f"  Fetching: {index_url}")
            sub_sitemaps = self._fetch_sitemap_entries(index_url, ns)
            for sub_url in (sub_sitemaps or []):
                print(f"    Fetching: {sub_url}")
                urls = self._fetch_blog_urls(sub_url, ns)
                all_urls.extend(urls)
                print(f"    -> {len(urls)} blog URLs")

        return all_urls

    def _fetch_sitemap_entries(self, url, ns):
        """Fetch <sitemap><loc> entries from a sitemap index XML"""
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            root = ElementTree.fromstring(response.content)
            return [loc.text.strip() for loc in root.findall('.//sm:sitemap/sm:loc', ns)]
        except Exception as e:
            print(f"  Error fetching {url}: {e}")
            return []

    def _fetch_blog_urls(self, url, ns):
        """Fetch <url><loc> entries from a sitemap and extract blog URLs"""
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            root = ElementTree.fromstring(response.content)
        except Exception as e:
            print(f"  Error fetching {url}: {e}")
            return []

        urls = []
        for loc in root.findall('.//sm:url/sm:loc', ns):
            blog_url = loc.text.strip()
            if blog_url.startswith(self.BLOG_URL_PREFIX):
                slug = self._url_to_slug(blog_url)
                if slug:
                    urls.append({'url': blog_url, 'slug': slug})
        return urls

    def _url_to_slug(self, url):
        """Convert blog URL to a unique slug for the database.

        New:    https://www.databricks.com/blog/some-slug -> some-slug
        Legacy: https://www.databricks.com/blog/2020/09/17/some-slug.html -> 2020-09-17-some-slug
        """
        path = url.replace(self.BLOG_URL_PREFIX, '').strip('/')
        if not path or path.startswith(('page/', 'category/', 'tag/', 'author/')):
            return None

        legacy_match = re.match(r'^(\d{4})/(\d{2})/(\d{2})/(.+?)(?:\.html)?$', path)
        if legacy_match:
            year, month, day, name = legacy_match.groups()
            return f"{year}-{month}-{day}-{name}"

        if '/' not in path:
            return path
        return None

    def _url_to_page_data_urls(self, url):
        """Convert a blog URL to Gatsby page-data JSON URLs (primary + fallback).

        Some new-style URLs are served by the legacy Gatsby app, so we return
        both paths and try them in order.

        Returns list of URLs to try: [primary, fallback]
        """
        path = url.replace(self.BLOG_URL_PREFIX, '').strip('/')

        legacy_match = re.match(r'^(\d{4}/\d{2}/\d{2}/.+\.html)$', path)
        if legacy_match:
            # Legacy URL: try legacy first, then new
            return [
                f"{self.BASE_URL}{self.LEGACY_PAGE_DATA.format(path=path)}",
                f"{self.BASE_URL}{self.NEW_PAGE_DATA.format(path=path)}",
            ]

        # New-style URL: try new first, then legacy
        return [
            f"{self.BASE_URL}{self.NEW_PAGE_DATA.format(path=path)}",
            f"{self.BASE_URL}{self.LEGACY_PAGE_DATA.format(path=path)}",
        ]

    # -------------------------------------------------------------------------
    # Glossary sitemap discovery
    # -------------------------------------------------------------------------

    GLOSSARY_SITEMAP_URL = 'https://www.databricks.com/glossaries-assets/sitemap/sitemap-index.xml'
    GLOSSARY_URL_PREFIX = 'https://www.databricks.com/glossary/'
    GLOSSARY_PAGE_DATA = '/glossaries-assets/page-data/glossary/{slug}/page-data.json'

    def fetch_glossary_urls(self):
        """Fetch all glossary page URLs from Databricks glossary sitemap.

        Walks: glossaries-assets/sitemap/sitemap-index.xml -> sitemap-0.xml files
        Filters to English-only URLs (skips /de/, /fr/, etc.)
        """
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        all_urls = []

        print("  Fetching glossary sitemap index...")
        sub_sitemaps = self._fetch_sitemap_entries(self.GLOSSARY_SITEMAP_URL, ns)
        if not sub_sitemaps:
            return []

        print(f"  Found {len(sub_sitemaps)} glossary sub-sitemaps")

        for sub_url in sub_sitemaps:
            print(f"    Fetching: {sub_url}")
            urls = self._fetch_glossary_urls_from_sitemap(sub_url, ns)
            all_urls.extend(urls)
            print(f"    -> {len(urls)} glossary URLs")

        return all_urls

    def _fetch_glossary_urls_from_sitemap(self, url, ns):
        """Fetch <url><loc> entries from a sitemap and extract glossary URLs (English only)"""
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            root = ElementTree.fromstring(response.content)
        except Exception as e:
            print(f"  Error fetching {url}: {e}")
            return []

        urls = []
        for loc in root.findall('.//sm:url/sm:loc', ns):
            page_url = loc.text.strip()
            if not page_url.startswith(self.GLOSSARY_URL_PREFIX):
                continue
            # Skip non-English: /de/glossary/, /fr/glossary/, etc.
            if re.search(r'databricks\.com/[a-z]{2}/glossary/', page_url):
                continue
            slug = page_url.replace(self.GLOSSARY_URL_PREFIX, '').strip('/')
            if slug and '/' not in slug:
                urls.append({'url': page_url, 'slug': f'glossary-{slug}'})
        return urls

    def scrape_glossary(self, slug, retries=3):
        """Fetch glossary page data from Gatsby page-data JSON endpoint.

        The DB slug is prefixed with 'glossary-', so we strip it to get the URL slug.
        JSON path: result.data.drupal.glossaryPage
        """
        # Strip the 'glossary-' prefix to get the actual URL slug
        url_slug = slug.replace('glossary-', '', 1)
        page_data_url = f"{self.BASE_URL}{self.GLOSSARY_PAGE_DATA.format(slug=url_slug)}"

        for attempt in range(retries):
            try:
                response = self.session.get(page_data_url, timeout=30)
                if response.status_code == 404:
                    return None
                response.raise_for_status()
                data = response.json()

                glossary_page = (data.get('result', {})
                                 .get('data', {})
                                 .get('drupal', {})
                                 .get('glossaryPage', {}))

                if not glossary_page:
                    return None

                title = glossary_page.get('title')
                if not title:
                    return None

                # Description from metatags
                description = ''
                for mt in (glossary_page.get('entityMetatags') or []):
                    if isinstance(mt, dict) and mt.get('key') == 'description':
                        description = mt.get('value', '')
                        break

                # Content: concatenate all fieldComponents body sections
                body_parts = []
                for component in (glossary_page.get('fieldComponents') or []):
                    entity = (component or {}).get('entity') or {}
                    field_body = entity.get('fieldBody') or {}
                    processed = field_body.get('processed', '')
                    if processed:
                        body_parts.append(processed)

                body_html = '\n'.join(body_parts)
                if not body_html or len(body_html) < 50:
                    return None

                content = self._html_to_markdown(body_html)
                if not content or len(content) < 100:
                    return None

                return {
                    'title': title,
                    'authors': [],
                    'date': None,
                    'description': description,
                    'summary': '',
                    'categories': None,
                    'content': content,
                }

            except requests.exceptions.RequestException:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None
            except (json.JSONDecodeError, KeyError, TypeError):
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None

        return None

    # -------------------------------------------------------------------------
    # Content scraping via page-data JSON
    # -------------------------------------------------------------------------

    def scrape_post(self, url, retries=3):
        """Fetch blog post data from Gatsby page-data JSON endpoint.

        Tries primary page-data URL first, then fallback (some new-style URLs
        are served by the legacy Gatsby app). Returns dict with title, authors,
        date, categories, content or None on failure.
        """
        page_data_urls = self._url_to_page_data_urls(url)

        for page_data_url in page_data_urls:
            result = self._fetch_article(page_data_url, retries)
            if result:
                return result

        return None

    def _fetch_article(self, page_data_url, retries):
        """Fetch and parse a single page-data JSON URL."""
        for attempt in range(retries):
            try:
                response = self.session.get(page_data_url, timeout=30)

                if response.status_code == 404:
                    return None

                response.raise_for_status()
                data = response.json()

                article = (data.get('result', {})
                           .get('data', {})
                           .get('drupal', {})
                           .get('article', {}))

                if not article:
                    return None  # Empty article - try fallback URL

                title = article.get('title')
                if not title:
                    return None

                # Authors (as list of names)
                authors = []
                for author_entry in (article.get('fieldAuthors') or []):
                    entity = (author_entry or {}).get('entity') or {}
                    name = entity.get('name')
                    if name:
                        authors.append(name)

                # Date
                date = None
                raw_date = article.get('entityCreatedRaw') or article.get('fieldDate')
                if raw_date:
                    match = re.match(r'(\d{4}-\d{2}-\d{2})', raw_date)
                    if match:
                        date = match.group(1)

                # Description (from metatags)
                description = ''
                for mt in (article.get('entityMetatags') or []):
                    if isinstance(mt, dict) and mt.get('key') == 'description':
                        description = mt.get('value', '')
                        break

                # AI Summary
                summary = ''
                ai_summary = article.get('fieldAiSummary')
                if isinstance(ai_summary, dict):
                    summary_html = ai_summary.get('processed', '')
                    if summary_html:
                        summary = self._html_to_markdown(summary_html)

                # Categories
                categories = []
                for cat_entry in (article.get('fieldCategories') or []):
                    entity = (cat_entry or {}).get('entity') or {}
                    name = entity.get('name')
                    if name:
                        categories.append(name)
                for tag_entry in (article.get('fieldTags') or []):
                    entity = (tag_entry or {}).get('entity') or {}
                    name = entity.get('name')
                    if name and name not in categories:
                        categories.append(name)
                categories_str = ', '.join(categories) if categories else None

                # Body HTML -> Markdown
                body = article.get('body', {})
                body_html = body.get('processed', '') if isinstance(body, dict) else ''
                if not body_html or len(body_html) < 50:
                    return None

                content = self._html_to_markdown(body_html)
                if not content or len(content) < 100:
                    return None

                return {
                    'title': title,
                    'authors': authors,
                    'date': date,
                    'description': description,
                    'summary': summary,
                    'categories': categories_str,
                    'content': content,
                }

            except requests.exceptions.RequestException as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None
            except (json.JSONDecodeError, KeyError, TypeError):
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None

        return None
