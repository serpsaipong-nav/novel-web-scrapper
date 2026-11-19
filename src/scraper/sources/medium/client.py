import re
import json
import time
from email.utils import parsedate_to_datetime
from scraper.core.markdown import HtmlToMarkdownMixin
from scraper.core.http import make_session
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup


class MediumScraper(HtmlToMarkdownMixin):
    """Handles RSS feed parsing and HTML-to-markdown conversion for Medium posts.

    Medium provides an RSS feed at https://medium.com/feed/@username that
    returns the latest posts with full HTML content in <content:encoded>.
    For small accounts (~10-11 posts), this covers all posts.
    """

    FEED_URL_TEMPLATE = 'https://medium.com/feed/@{username}'

    GRAPHQL_URL = 'https://medium.com/_/graphql'

    GRAPHQL_QUERY = '''
    query PostPage($postId: ID!) {
        post(id: $postId) {
            id
            title
            creator { name }
            content {
                bodyModel {
                    paragraphs {
                        text
                        type
                        name
                        href
                        metadata { id originalWidth originalHeight }
                        markups { type start end href }
                    }
                }
            }
        }
    }
    '''

    def __init__(self, sid=None, uid=None):
        self.sid = sid
        self.uid = uid
        self.authenticated = bool(sid and uid)
        self.session = make_session()
        if sid:
            self.session.cookies.set('sid', sid, domain='.medium.com')
        if uid:
            self.session.cookies.set('uid', uid, domain='.medium.com')

    # -------------------------------------------------------------------------
    # RSS feed discovery
    # -------------------------------------------------------------------------

    def fetch_feed_posts(self, username):
        """Fetch all posts from a Medium user's RSS feed.

        Returns list of dicts with: slug, url, title, author, description,
        publish_date, updated_date, categories, content_html
        """
        feed_url = self.FEED_URL_TEMPLATE.format(username=username)
        print(f"  Fetching RSS feed: {feed_url}")

        try:
            response = self.session.get(feed_url, timeout=30)
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            print(f"  Error fetching feed: {e}")
            return []

        soup = BeautifulSoup(response.content, 'xml')
        items = soup.find_all('item')
        print(f"  Found {len(items)} items in feed")

        posts = []
        for item in items:
            post = self._parse_feed_item(item, username)
            if post:
                posts.append(post)

        return posts

    def _parse_feed_item(self, item, username):
        """Parse a single RSS <item> element into a post dict"""
        title = item.find('title')
        title = title.get_text(strip=True) if title else None

        link = item.find('link')
        url = link.get_text(strip=True) if link else None
        if not url:
            return None

        slug = self._url_to_slug(url)
        if not slug:
            return None

        # Author
        creator = item.find('dc:creator')
        author = creator.get_text(strip=True) if creator else None

        # Description
        description_elem = item.find('description')
        description = ''
        if description_elem:
            desc_text = description_elem.get_text(strip=True)
            # Description is often HTML snippet, extract plain text
            desc_soup = BeautifulSoup(desc_text, 'html.parser')
            description = desc_soup.get_text(strip=True)
            # Truncate long descriptions
            if len(description) > 300:
                description = description[:297] + '...'

        # Dates
        pub_date = item.find('pubDate')
        publish_date = self._parse_rss_date(pub_date.get_text(strip=True)) if pub_date else None

        updated = item.find('atom:updated') or item.find('updated')
        updated_date = self._parse_rss_date(updated.get_text(strip=True)) if updated else None

        # Categories/tags
        categories = []
        for cat in item.find_all('category'):
            cat_text = cat.get_text(strip=True)
            if cat_text:
                categories.append(cat_text)
        categories_str = ', '.join(categories) if categories else None

        # Full content HTML
        content_encoded = item.find('content:encoded')
        content_html = content_encoded.get_text() if content_encoded else None

        return {
            'slug': slug,
            'username': username,
            'url': url,
            'title': title,
            'author': author,
            'description': description,
            'publish_date': publish_date,
            'updated_date': updated_date,
            'categories': categories_str,
            'content_html': content_html,
        }

    def _url_to_slug(self, url):
        """Extract slug from Medium URL.

        Handles:
          https://medium.com/@user/some-post-title-abc123def456 -> some-post-title-abc123def456
          https://blog.dataengineerthings.org/some-post-slug-abc123 -> some-post-slug-abc123
          https://medium.com/some-publication/some-post-abc123 -> some-post-abc123
        """
        parsed = urlparse(url)
        path = parsed.path.strip('/')

        # Remove @username prefix if present
        parts = path.split('/')
        # Filter out empty parts and @username parts
        slug_parts = [p for p in parts if p and not p.startswith('@')]

        if slug_parts:
            return slug_parts[-1]
        return None

    def _parse_rss_date(self, date_str):
        """Parse RFC 2822 date string to YYYY-MM-DD format"""
        if not date_str:
            return None
        try:
            dt = parsedate_to_datetime(date_str)
            return dt.strftime('%Y-%m-%d')
        except (ValueError, TypeError):
            # Try ISO format fallback
            match = re.match(r'(\d{4}-\d{2}-\d{2})', date_str)
            if match:
                return match.group(1)
            return None

    # -------------------------------------------------------------------------
    # Page content fetching (fallback when RSS has no content:encoded)
    # -------------------------------------------------------------------------

    def fetch_post_content(self, url, retries=3):
        """Fetch full article HTML from a Medium post URL.

        Used as fallback when RSS feed doesn't include content:encoded
        (e.g. for publication posts). Extracts the <article> element.
        When sid cookie is configured, sends it to authenticate for
        member-only content (including custom domain publications).

        Returns HTML string or None on failure.
        """
        # For custom domains (not medium.com), the session cookie won't
        # auto-send, so pass sid explicitly via cookies parameter
        extra_cookies = {}
        if self.sid:
            domain = urlparse(url).hostname or ''
            if 'medium.com' not in domain:
                extra_cookies['sid'] = self.sid

        for attempt in range(retries):
            try:
                response = self.session.get(
                    url, timeout=30, cookies=extra_cookies or None
                )
                if response.status_code == 403:
                    # Cloudflare block — no retry will help
                    return None
                response.raise_for_status()

                soup = BeautifulSoup(response.text, 'html.parser')
                article = soup.find('article')
                if article:
                    return str(article)

                return None
            except requests.exceptions.RequestException:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None
        return None

    # -------------------------------------------------------------------------
    # GraphQL API fetching (authenticated, for member-only posts)
    # -------------------------------------------------------------------------

    def fetch_post_graphql(self, post_id, retries=3):
        """Fetch full post content via Medium's GraphQL API.

        Requires valid sid + uid cookies. Returns markdown string or None.
        The post_id is the hex ID from the Medium URL suffix (e.g. 'abc123def456').
        """
        if not self.authenticated:
            return None

        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'Cookie': f'sid={self.sid}; uid={self.uid}',
        }

        payload = {
            'operationName': 'PostPage',
            'variables': {'postId': post_id},
            'query': self.GRAPHQL_QUERY,
        }

        for attempt in range(retries):
            try:
                response = self.session.post(
                    self.GRAPHQL_URL, json=payload,
                    headers=headers, timeout=30
                )
                response.raise_for_status()
                data = response.json()

                post = data.get('data', {}).get('post')
                if not post or not post.get('content'):
                    return None

                paragraphs = (post['content']
                              .get('bodyModel', {})
                              .get('paragraphs', []))
                if len(paragraphs) < 3:
                    return None

                return self._paragraphs_to_markdown(paragraphs)

            except (requests.exceptions.RequestException, json.JSONDecodeError,
                    KeyError, TypeError):
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return None
        return None

    def _extract_post_id(self, url):
        """Extract the hex post ID from a Medium URL.

        Medium URLs end with a hex ID after the last dash:
          https://blog.example.com/some-post-title-abc123def456
          -> abc123def456
        """
        path = urlparse(url).path.strip('/')
        slug = path.split('/')[-1] if '/' in path else path
        # Remove query params from slug
        slug = slug.split('?')[0]
        # The post ID is the last segment after the final dash
        # It's typically 12 hex chars
        match = re.search(r'-([0-9a-f]{8,})$', slug)
        if match:
            return match.group(1)
        return None

    def _paragraphs_to_markdown(self, paragraphs):
        """Convert Medium GraphQL paragraphs to markdown.

        Paragraph types: P, H3, H4, IMG, BQ, ULI, OLI, PRE
        Markup types: STRONG, EM, CODE, A (links)
        """
        lines = []
        # Skip the first H3 (title) and H4 (subtitle) — they're in frontmatter
        skip_initial_headers = True

        for para in paragraphs:
            ptype = para.get('type', '')
            text = para.get('text', '')
            markups = para.get('markups') or []
            metadata = para.get('metadata')

            if skip_initial_headers and ptype in ('H3', 'H4'):
                continue
            if ptype not in ('H3', 'H4'):
                skip_initial_headers = False

            # Apply inline markups (bold, italic, code, links)
            if text and markups:
                text = self._apply_markups(text, markups)

            if ptype == 'P':
                lines.append('')
                lines.append(text)

            elif ptype == 'H3':
                lines.append('')
                lines.append(f'## {text}')
                lines.append('')

            elif ptype == 'H4':
                lines.append('')
                lines.append(f'### {text}')
                lines.append('')

            elif ptype == 'IMG':
                if metadata and metadata.get('id'):
                    img_id = metadata['id']
                    img_url = f'https://cdn-images-1.medium.com/max/1024/{img_id}'
                    lines.append('')
                    lines.append(f'![{text}]({img_url})')
                    lines.append('')

            elif ptype == 'BQ':
                lines.append('')
                for line in text.split('\n'):
                    if line.strip():
                        lines.append(f'> {line.strip()}')
                lines.append('')

            elif ptype == 'ULI':
                lines.append(f'- {text}')

            elif ptype == 'OLI':
                lines.append(f'1. {text}')

            elif ptype == 'PRE':
                lines.append('')
                lines.append('```')
                lines.append(para.get('text', ''))  # Use raw text for code
                lines.append('```')
                lines.append('')

            elif ptype == 'MIXTAPE_EMBED':
                # Embedded link card — render as link
                href = para.get('href', '')
                if href:
                    lines.append('')
                    lines.append(f'[{text or href}]({href})')
                    lines.append('')

            else:
                if text:
                    lines.append('')
                    lines.append(text)

        result = '\n'.join(lines)
        result = re.sub(r'\n{3,}', '\n\n', result)
        return result.strip()

    def _apply_markups(self, text, markups):
        """Apply Medium markup annotations to text.

        Markups have start/end positions and types (STRONG, EM, CODE, A).
        Process from end to start to preserve positions.
        """
        # Sort markups by start position descending so insertions
        # don't shift positions of earlier markups
        sorted_markups = sorted(markups, key=lambda m: m.get('start', 0),
                                reverse=True)

        for markup in sorted_markups:
            mtype = markup.get('type', '')
            start = markup.get('start', 0)
            end = markup.get('end', 0)
            href = markup.get('href', '')
            segment = text[start:end]

            if not segment.strip():
                continue

            if mtype == 'STRONG':
                replacement = f'**{segment}**'
            elif mtype == 'EM':
                replacement = f'*{segment}*'
            elif mtype == 'CODE':
                replacement = f'`{segment}`'
            elif mtype == 'A' and href:
                replacement = f'[{segment}]({href})'
            else:
                continue

            text = text[:start] + replacement + text[end:]

        return text

    # -------------------------------------------------------------------------
    # HTML to Markdown conversion (from stored content_html)
    # -------------------------------------------------------------------------

    def parse_post_from_html(self, content_html):
        """Convert stored HTML content to markdown (no HTTP request needed).

        Returns markdown string or None if content is too short.
        """
        if not content_html or len(content_html) < 50:
            return None

        content = self._html_to_markdown(content_html)
        if not content or len(content) < 100:
            return None

        return content
