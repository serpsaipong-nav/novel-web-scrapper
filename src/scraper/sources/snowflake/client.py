import re
import json
import time
from scraper.core.markdown import MarkdownTableMixin
from scraper.core.http import make_session
from xml.etree import ElementTree
import requests
from bs4 import BeautifulSoup


class SnowflakeScraper(MarkdownTableMixin):
    """Handles sitemap discovery and blog content extraction via HTML parsing.

    Snowflake's blog is a standard web application. We fetch blog post URLs
    from their XML sitemap, then scrape each post's HTML to extract the article
    content — no browser needed.

    Blog URL pattern:
      https://www.snowflake.com/blog/{slug}/
    """

    # Sitemap entry points to try in order
    SITEMAP_URLS = [
        'https://www.snowflake.com/sitemap.xml',
        'https://www.snowflake.com/sitemap_index.xml',
        'https://www.snowflake.com/blog/sitemap.xml',
    ]

    BLOG_URL_PREFIXES = [
        'https://www.snowflake.com/blog/',
        'https://www.snowflake.com/en-us/blog/',
    ]

    BASE_URL = 'https://www.snowflake.com'

    def __init__(self):
        self.session = make_session(**{'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8', 'Accept-Language': 'en-US,en;q=0.5'})

    # -------------------------------------------------------------------------
    # Sitemap discovery
    # -------------------------------------------------------------------------

    def fetch_sitemap_urls(self):
        """Fetch all blog post URLs from Snowflake sitemaps.

        Tries multiple sitemap entry points; walks nested sitemap indexes.
        Returns list of {'url': ..., 'slug': ...} dicts.
        """
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        all_urls = []

        # Try each entry point until we find one that works
        for entry_url in self.SITEMAP_URLS:
            print(f"  Trying sitemap: {entry_url}")
            try:
                resp = self.session.get(entry_url, timeout=30)
                if resp.status_code == 404:
                    print(f"    Not found (404)")
                    continue
                resp.raise_for_status()
            except requests.exceptions.RequestException as e:
                print(f"    Error: {e}")
                continue

            root = ElementTree.fromstring(resp.content)

            # Check if this is a sitemap index (contains <sitemap> elements)
            child_sitemaps = root.findall('.//sm:sitemap/sm:loc', ns)

            if child_sitemaps:
                print(f"  Found sitemap index with {len(child_sitemaps)} entries")
                blog_sitemaps = [
                    loc.text.strip() for loc in child_sitemaps
                    if 'blog' in loc.text.lower()
                ]
                other_sitemaps = [
                    loc.text.strip() for loc in child_sitemaps
                    if 'blog' not in loc.text.lower()
                ]

                # Prioritize blog-specific sitemaps; fall back to all
                to_process = blog_sitemaps if blog_sitemaps else [
                    loc.text.strip() for loc in child_sitemaps
                ]
                print(f"  Processing {len(to_process)} sitemap(s)")

                for sub_url in to_process:
                    print(f"    Fetching: {sub_url}")
                    urls = self._fetch_blog_urls_from_sitemap(sub_url, ns)
                    all_urls.extend(urls)
                    if urls:
                        print(f"    -> {len(urls)} blog URLs")

            else:
                # Direct sitemap (contains <url> elements)
                print(f"  Processing as direct sitemap")
                urls = self._extract_blog_urls(root, ns)
                all_urls.extend(urls)
                print(f"  -> {len(urls)} blog URLs")

            if all_urls:
                break  # Found URLs, no need to try other entry points

        return all_urls

    def _fetch_blog_urls_from_sitemap(self, url, ns):
        """Fetch a child sitemap and extract blog URLs"""
        try:
            resp = self.session.get(url, timeout=30)
            if resp.status_code == 404:
                return []
            resp.raise_for_status()
            root = ElementTree.fromstring(resp.content)
        except Exception as e:
            print(f"    Error fetching {url}: {e}")
            return []

        # Might be another index
        child_sitemaps = root.findall('.//sm:sitemap/sm:loc', ns)
        if child_sitemaps:
            all_urls = []
            for loc in child_sitemaps:
                sub_url = loc.text.strip()
                if 'blog' in sub_url.lower() or not child_sitemaps:
                    all_urls.extend(self._fetch_blog_urls_from_sitemap(sub_url, ns))
            return all_urls

        return self._extract_blog_urls(root, ns)

    def _extract_blog_urls(self, root, ns):
        """Extract blog post URLs from a <urlset> sitemap root"""
        urls = []
        for loc in root.findall('.//sm:url/sm:loc', ns):
            raw_url = loc.text.strip()
            if self._is_blog_url(raw_url):
                slug = self._url_to_slug(raw_url)
                if slug:
                    urls.append({'url': raw_url, 'slug': slug})
        return urls

    def _is_blog_url(self, url):
        """Return True if URL looks like a Snowflake blog post"""
        for prefix in self.BLOG_URL_PREFIXES:
            if url.startswith(prefix):
                path = url[len(prefix):].strip('/')
                # Skip listing/pagination/category pages
                if not path:
                    return False
                if re.match(r'^(page|category|tag|author|wp-json|feed|archive)(/|$)', path):
                    return False
                if re.match(r'^\d+$', path):  # Pure number = pagination
                    return False
                return True
        return False

    def _url_to_slug(self, url):
        """Convert blog URL to a database slug"""
        for prefix in self.BLOG_URL_PREFIXES:
            if url.startswith(prefix):
                slug = url[len(prefix):].strip('/')
                # Normalize: replace slashes with hyphens for dated paths
                slug = slug.replace('/', '-')
                return slug if slug else None
        return None

    # -------------------------------------------------------------------------
    # Content scraping via HTML
    # -------------------------------------------------------------------------

    def scrape_post(self, url, retries=3):
        """Fetch blog post HTML and extract article content.

        Returns dict with title, authors, date, description, content, categories
        or None on failure.
        """
        for attempt in range(retries):
            try:
                resp = self.session.get(url, timeout=30)

                if resp.status_code == 404:
                    return None
                if resp.status_code == 403:
                    return None

                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, 'lxml')
                return self._parse_article(soup, url)

            except requests.exceptions.RequestException:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None

        return None

    def _parse_article(self, soup, url):
        """Extract article fields from parsed HTML"""

        # --- Title ---
        title = None
        # Try structured metadata first
        og_title = soup.find('meta', property='og:title')
        if og_title:
            title = og_title.get('content', '').strip()
        if not title:
            h1 = soup.find('h1')
            if h1:
                title = h1.get_text(strip=True)
        if not title:
            page_title = soup.find('title')
            if page_title:
                raw = page_title.get_text(strip=True)
                # Strip " | Snowflake" suffix
                title = re.sub(r'\s*[|\-–]\s*Snowflake.*$', '', raw).strip()
        if not title:
            return None

        # --- Description ---
        description = ''
        og_desc = soup.find('meta', property='og:description')
        if og_desc:
            description = og_desc.get('content', '').strip()
        if not description:
            meta_desc = soup.find('meta', attrs={'name': 'description'})
            if meta_desc:
                description = meta_desc.get('content', '').strip()

        # --- Published date ---
        date = None
        # Try JSON-LD schema
        for script in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(script.string or '')
                if isinstance(data, list):
                    data = data[0]
                raw_date = data.get('datePublished') or data.get('dateCreated') or ''
                if raw_date:
                    m = re.match(r'(\d{4}-\d{2}-\d{2})', raw_date)
                    if m:
                        date = m.group(1)
                        break
            except (json.JSONDecodeError, AttributeError):
                continue

        # Try meta tags
        if not date:
            for attr_name in ['article:published_time', 'article:published', 'datePublished']:
                tag = soup.find('meta', property=attr_name) or soup.find('meta', attrs={'name': attr_name})
                if tag:
                    raw = tag.get('content', '')
                    m = re.match(r'(\d{4}-\d{2}-\d{2})', raw)
                    if m:
                        date = m.group(1)
                        break

        # Try time elements
        if not date:
            time_elem = soup.find('time')
            if time_elem:
                raw = time_elem.get('datetime', '') or time_elem.get_text()
                m = re.match(r'(\d{4}-\d{2}-\d{2})', raw)
                if m:
                    date = m.group(1)

        # --- Authors ---
        authors = []
        # JSON-LD author
        for script in soup.find_all('script', type='application/ld+json'):
            try:
                data = json.loads(script.string or '')
                if isinstance(data, list):
                    data = data[0]
                author_data = data.get('author')
                if author_data:
                    if isinstance(author_data, dict):
                        name = author_data.get('name', '')
                        if name:
                            authors.append(name)
                    elif isinstance(author_data, list):
                        for a in author_data:
                            if isinstance(a, dict):
                                name = a.get('name', '')
                                if name:
                                    authors.append(name)
                    break
            except (json.JSONDecodeError, AttributeError):
                continue

        # Meta author fallback
        if not authors:
            meta_author = soup.find('meta', attrs={'name': 'author'})
            if meta_author:
                name = meta_author.get('content', '').strip()
                if name:
                    authors = [name]

        # --- Categories / Tags ---
        categories = []
        # Try meta keywords
        meta_kw = soup.find('meta', attrs={'name': 'keywords'})
        if meta_kw:
            kw_str = meta_kw.get('content', '')
            categories = [k.strip() for k in kw_str.split(',') if k.strip()]

        # Try article:tag meta
        for tag_meta in soup.find_all('meta', property='article:tag'):
            tag_name = tag_meta.get('content', '').strip()
            if tag_name and tag_name not in categories:
                categories.append(tag_name)

        categories_str = ', '.join(categories) if categories else None

        # --- Content ---
        content = self._extract_content(soup)
        if not content or len(content) < 100:
            return None

        return {
            'title': title,
            'authors': authors,
            'date': date,
            'description': description,
            'categories': categories_str,
            'content': content,
        }

    def _extract_content(self, soup):
        """Extract main article content from HTML"""
        # Remove unwanted elements first
        for tag in soup.find_all(['script', 'style', 'nav', 'footer', 'header',
                                   'iframe', 'noscript', 'aside']):
            tag.decompose()

        # Common selectors for article content (in priority order)
        content_selectors = [
            # Semantic HTML
            ('tag', 'article'),
            # Common class patterns
            ('class_contains', 'article-content'),
            ('class_contains', 'article-body'),
            ('class_contains', 'post-content'),
            ('class_contains', 'blog-content'),
            ('class_contains', 'entry-content'),
            ('class_contains', 'content-body'),
            ('class_contains', 'blog-body'),
            ('class_contains', 'rich-text'),
            # Role attribute
            ('role', 'main'),
            # Fallback: main tag
            ('tag', 'main'),
        ]

        article_elem = None
        for selector_type, selector_value in content_selectors:
            if selector_type == 'tag':
                article_elem = soup.find(selector_value)
            elif selector_type == 'class_contains':
                article_elem = soup.find(class_=re.compile(selector_value, re.I))
            elif selector_type == 'role':
                article_elem = soup.find(attrs={'role': selector_value})

            if article_elem:
                # Verify it has meaningful content
                text = article_elem.get_text(strip=True)
                if len(text) >= 200:
                    break
                article_elem = None

        if not article_elem:
            # Last resort: body
            article_elem = soup.find('body')

        if not article_elem:
            return None

        return self._html_to_markdown(article_elem)

    # -------------------------------------------------------------------------
    # HTML to Markdown conversion
    # -------------------------------------------------------------------------

    def _html_to_markdown(self, elem):
        """Convert HTML element tree to markdown"""
        lines = []
        for child in elem.children:
            if hasattr(child, 'name') and child.name:
                self._process_element(child, lines)
            elif child.string and child.string.strip():
                lines.append(child.string.strip())

        text = '\n'.join(lines)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    def _process_element(self, elem, lines, depth=0):
        """Recursively convert HTML elements to markdown"""
        if elem.name is None:
            text = elem.string
            if text and text.strip():
                lines.append(text.strip())
            return

        tag = elem.name.lower() if elem.name else ''

        skip_tags = {'script', 'style', 'nav', 'footer', 'header', 'iframe',
                     'noscript', 'svg', 'aside', 'form', 'button', 'input'}
        if tag in skip_tags:
            return

        skip_classes = {'share', 'social', 'sidebar', 'related', 'comment',
                        'newsletter', 'cta', 'navigation', 'subscribe', 'promo',
                        'banner', 'popup', 'modal', 'cookie', 'ad', 'advertisement'}
        elem_classes = ' '.join(elem.get('class', [])).lower()
        if any(c in elem_classes for c in skip_classes):
            return

        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            level = int(tag[1])
            text = elem.get_text(strip=True)
            if text:
                lines.append('')
                lines.append(f"{'#' * level} {text}")
                lines.append('')

        elif tag == 'p':
            text = self._inline_to_markdown(elem)
            if text.strip():
                lines.append('')
                lines.append(text)
                lines.append('')

        elif tag == 'blockquote':
            text = elem.get_text(strip=True)
            if text:
                lines.append('')
                for line in text.split('\n'):
                    line = line.strip()
                    if line:
                        lines.append(f"> {line}")
                lines.append('')

        elif tag in ('ul', 'ol'):
            lines.append('')
            for i, li in enumerate(elem.find_all('li', recursive=False)):
                text = self._inline_to_markdown(li)
                if text.strip():
                    prefix = f"{i+1}." if tag == 'ol' else '-'
                    lines.append(f"{prefix} {text.strip()}")
            lines.append('')

        elif tag == 'pre':
            code = elem.find('code')
            if code:
                lang = ''
                for cls in code.get('class', []):
                    if cls.startswith('language-'):
                        lang = cls.replace('language-', '')
                        break
                lines.append('')
                lines.append(f'```{lang}')
                lines.append(code.get_text())
                lines.append('```')
                lines.append('')
            else:
                lines.append('')
                lines.append('```')
                lines.append(elem.get_text())
                lines.append('```')
                lines.append('')

        elif tag == 'img':
            src = elem.get('src', '')
            alt = elem.get('alt', '')
            if src and not src.startswith('data:'):
                lines.append(f'![{alt}]({src})')

        elif tag == 'figure':
            img = elem.find('img')
            if img:
                src = img.get('src', '')
                alt = img.get('alt', '')
                if src and not src.startswith('data:'):
                    lines.append('')
                    lines.append(f'![{alt}]({src})')
                    caption = elem.find('figcaption')
                    if caption:
                        lines.append(f'*{caption.get_text(strip=True)}*')
                    lines.append('')
            else:
                for child in elem.children:
                    if hasattr(child, 'name') and child.name:
                        self._process_element(child, lines, depth + 1)

        elif tag == 'table':
            lines.append('')
            self._table_to_markdown(elem, lines)
            lines.append('')

        elif tag == 'hr':
            lines.append('')
            lines.append('---')
            lines.append('')

        elif tag in ('div', 'section', 'article', 'main', 'span', 'a',
                     'li', 'td', 'th'):
            for child in elem.children:
                if hasattr(child, 'name') and child.name:
                    self._process_element(child, lines, depth + 1)
                elif child.string and child.string.strip():
                    lines.append(child.string.strip())

        else:
            for child in elem.children:
                if hasattr(child, 'name') and child.name:
                    self._process_element(child, lines, depth + 1)
                elif child.string and child.string.strip():
                    lines.append(child.string.strip())

    def _inline_to_markdown(self, elem):
        """Convert inline HTML to markdown text"""
        parts = []
        for child in elem.children:
            if child.name is None:
                if child.string:
                    parts.append(child.string)
            elif child.name in ('strong', 'b'):
                text = child.get_text()
                if text.strip():
                    parts.append(f'**{text.strip()}**')
            elif child.name in ('em', 'i'):
                text = child.get_text()
                if text.strip():
                    parts.append(f'*{text.strip()}*')
            elif child.name == 'code':
                text = child.get_text()
                if text.strip():
                    parts.append(f'`{text.strip()}`')
            elif child.name == 'a':
                text = child.get_text(strip=True)
                href = child.get('href', '')
                if text and href:
                    parts.append(f'[{text}]({href})')
                elif text:
                    parts.append(text)
            elif child.name == 'br':
                parts.append('\n')
            elif child.name == 'img':
                src = child.get('src', '')
                alt = child.get('alt', '')
                if src and not src.startswith('data:'):
                    parts.append(f'![{alt}]({src})')
            else:
                text = child.get_text()
                if text:
                    parts.append(text)
        return ''.join(parts)
