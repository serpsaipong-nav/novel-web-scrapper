import re
import time
from scraper.core.markdown import HtmlToMarkdownMixin
from scraper.core.http import make_session
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup


try:
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api._errors import TranscriptsDisabled, NoTranscriptFound, VideoUnavailable
    HAS_YOUTUBE_TRANSCRIPT = True
except ImportError:
    HAS_YOUTUBE_TRANSCRIPT = False


class RaindropScraper(HtmlToMarkdownMixin):
    """Handles Raindrop.io API and web page scraping.

    Fetches bookmarks from Raindrop.io REST API, then scrapes the actual
    web pages to extract article content as markdown.
    """

    API_BASE = 'https://api.raindrop.io/rest/v1'

    # Known Medium domains (besides medium.com and *.medium.com)
    DEFAULT_MEDIUM_DOMAINS = [
        'towardsdatascience.com',
        'betterprogramming.pub',
        'levelup.gitconnected.com',
        'javascript.plainenglish.io',
        'blog.devgenius.io',
        'python.plainenglish.io',
        'itnext.io',
        'blog.bitsrc.io',
        'medium.datadriveninvestor.com',
        'betterhumans.pub',
        'entrepreneurshandbook.co',
    ]

    def __init__(self, token, extra_medium_domains=None):
        self.session = make_session(Authorization=f'Bearer {token}')
        self.medium_domains = set(self.DEFAULT_MEDIUM_DOMAINS)
        if extra_medium_domains:
            self.medium_domains.update(extra_medium_domains)

    # -------------------------------------------------------------------------
    # Raindrop.io API
    # -------------------------------------------------------------------------

    def fetch_all_bookmarks(self):
        """Fetch all bookmarks from Raindrop.io (paginates automatically).

        Uses GET /rest/v1/raindrops/0 which returns all unsorted bookmarks.
        Raindrop API uses collection_id=0 for "All bookmarks".
        """
        all_items = []
        page = 0
        per_page = 50

        while True:
            try:
                response = self.session.get(
                    f'{self.API_BASE}/raindrops/0',
                    params={'page': page, 'perpage': per_page},
                    timeout=30
                )
                response.raise_for_status()
                data = response.json()

                items = data.get('items', [])
                if not items:
                    break

                all_items.extend(items)
                page += 1

                if len(items) < per_page:
                    break

            except requests.exceptions.RequestException as e:
                print(f"  Error fetching page {page}: {e}")
                break

        return all_items

    # -------------------------------------------------------------------------
    # Medium URL detection
    # -------------------------------------------------------------------------

    def is_medium_url(self, url):
        """Check if a URL is a Medium post.

        Detects:
        - medium.com/@user/slug
        - *.medium.com/slug
        - Known Medium publication custom domains
        """
        try:
            parsed = urlparse(url)
            hostname = parsed.hostname or ''
        except Exception:
            return False

        if hostname == 'medium.com':
            return True
        if hostname.endswith('.medium.com'):
            return True
        if hostname in self.medium_domains:
            return True

        return False

    def _extract_medium_slug(self, url):
        """Extract a slug from a Medium URL for the medium_posts table."""
        try:
            parsed = urlparse(url)
            path = parsed.path.strip('/')
            # Medium URLs end with slug-<hex_id>
            # e.g. /some-article-title-abc123def456
            parts = path.split('/')
            slug = parts[-1] if parts else path
            # Remove .html suffix if present
            slug = re.sub(r'\.html$', '', slug)
            return slug or None
        except Exception:
            return None

    # -------------------------------------------------------------------------
    # YouTube URL detection and transcript fetching
    # -------------------------------------------------------------------------

    def is_youtube_url(self, url):
        """Check if a URL is a YouTube video.

        Detects: youtube.com, youtu.be, m.youtube.com
        """
        try:
            parsed = urlparse(url)
            hostname = parsed.hostname or ''
        except Exception:
            return False

        return hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be')

    def _extract_video_id(self, url):
        """Extract video ID from a YouTube URL.

        Handles /watch?v=ID, youtu.be/ID, /shorts/ID, /embed/ID
        """
        try:
            parsed = urlparse(url)
            hostname = parsed.hostname or ''

            if hostname == 'youtu.be':
                return parsed.path.strip('/')

            path = parsed.path
            if path.startswith('/watch'):
                from urllib.parse import parse_qs
                params = parse_qs(parsed.query)
                ids = params.get('v', [])
                return ids[0] if ids else None
            for prefix in ('/shorts/', '/embed/', '/v/'):
                if path.startswith(prefix):
                    return path[len(prefix):].strip('/').split('/')[0]

            return None
        except Exception:
            return None

    def fetch_youtube_content(self, url, retries=3):
        """Fetch YouTube video transcript and metadata.

        Returns dict on success: {title, author, date, description, content}
        Returns error dict on failure: {error: True, reason, detail, html}
        """
        video_id = self._extract_video_id(url)
        if not video_id:
            return {
                'error': True,
                'reason': 'parse_error',
                'detail': f'Could not extract video ID from {url}',
                'html': '',
            }

        # Fetch metadata via oEmbed (no API key needed)
        title = None
        author = None
        try:
            oembed_resp = requests.get(
                'https://www.youtube.com/oembed',
                params={'url': url, 'format': 'json'},
                timeout=15,
            )
            if oembed_resp.status_code == 200:
                oembed = oembed_resp.json()
                title = oembed.get('title')
                author = oembed.get('author_name')
        except Exception:
            pass

        # Fetch transcript
        last_error = None
        for attempt in range(retries):
            try:
                ytt = YouTubeTranscriptApi()
                try:
                    transcript = ytt.fetch(video_id, languages=['en', 'en-US', 'en-GB'])
                except (NoTranscriptFound,):
                    # Fallback: get first available transcript
                    transcript_list = ytt.list(video_id)
                    first = next(iter(transcript_list))
                    transcript = ytt.fetch(video_id, languages=[first.language_code])

                # Format transcript as plain text paragraphs
                snippets = [snippet.text for snippet in transcript.snippets]
                transcript_text = '\n\n'.join(snippets)

                # Build content
                content_parts = [
                    f'**Video:** [{title or "YouTube Video"}]({url})',
                ]
                if author:
                    content_parts.append(f'**Channel:** {author}')
                content_parts.append('')
                content_parts.append('## Transcript')
                content_parts.append('')
                content_parts.append(transcript_text)

                content = '\n'.join(content_parts)

                return {
                    'title': title or f'YouTube - {video_id}',
                    'author': author,
                    'date': None,
                    'description': f'Transcript of YouTube video {video_id}',
                    'content': content,
                }

            except (TranscriptsDisabled, VideoUnavailable) as e:
                # Non-retryable
                return {
                    'error': True,
                    'reason': 'no_content',
                    'detail': f'{type(e).__name__}: {e}',
                    'html': '',
                }

            except Exception as e:
                last_error = {
                    'error': True,
                    'reason': 'parse_error',
                    'detail': f'{type(e).__name__}: {e}',
                    'html': '',
                }
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return last_error

        return last_error or {
            'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted', 'html': ''
        }

    # -------------------------------------------------------------------------
    # Firebase Dynamic Link resolution
    # -------------------------------------------------------------------------

    FIREBASE_DYNAMIC_LINK_DOMAINS = {'search.app', 'share.google'}

    def _resolve_firebase_dynamic_link(self, url):
        """Resolve a Firebase Dynamic Link (search.app, share.google) to its destination URL.

        Firebase serves a 302 redirect when the request looks like curl (no browser
        fingerprinting headers). Using urllib.request with a curl User-Agent reliably
        follows the redirect chain to the real article URL.

        Returns the resolved destination URL, or the original URL on failure.
        """
        import urllib.request as _urllib_request
        try:
            parsed = urlparse(url)
            if parsed.hostname not in self.FIREBASE_DYNAMIC_LINK_DOMAINS:
                return url

            req = _urllib_request.Request(url, headers={'User-Agent': 'curl/7.88.1'})
            resp = _urllib_request.urlopen(req, timeout=20)
            final_url = resp.url

            parsed_final = urlparse(final_url)
            if parsed_final.hostname and parsed_final.hostname not in self.FIREBASE_DYNAMIC_LINK_DOMAINS:
                return final_url

            return url
        except Exception:
            return url

    # -------------------------------------------------------------------------
    # Page scraping
    # -------------------------------------------------------------------------

    def fetch_page_content(self, url, retries=3):
        """Fetch a web page and extract article content as markdown.

        Returns dict on success: {title, author, date, description, content}
        Returns error dict on failure: {error: True, reason, detail, html}
        """
        # Resolve Firebase Dynamic Links (search.app, share.google) before scraping
        resolved_url = self._resolve_firebase_dynamic_link(url)
        if resolved_url != url:
            return self.fetch_page_content(resolved_url, retries=retries)

        last_error = None
        raw_html = ''

        for attempt in range(retries):
            try:
                response = requests.get(
                    url,
                    headers={
                        'User-Agent': (
                            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                            'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
                        ),
                    },
                    timeout=30,
                    allow_redirects=True,
                )
                raw_html = response.text[:5000]
                response.raise_for_status()

                soup = BeautifulSoup(response.text, 'html.parser')

                # Extract metadata from <meta> tags
                title = self._extract_meta(soup, 'og:title') or self._extract_title(soup)
                author = self._extract_meta(soup, 'author') or self._extract_meta(soup, 'article:author')
                date = self._extract_meta(soup, 'article:published_time') or self._extract_meta(soup, 'date')
                description = self._extract_meta(soup, 'og:description') or self._extract_meta(soup, 'description')

                # Parse date to YYYY-MM-DD
                if date:
                    match = re.match(r'(\d{4}-\d{2}-\d{2})', date)
                    date = match.group(1) if match else None

                # Extract article content
                article = (
                    soup.find('article') or
                    soup.find('main') or
                    soup.find('div', class_=re.compile(r'post|article|content|entry', re.I)) or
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
                        'detail': f'No article/main/body element found at {url}',
                        'html': raw_html,
                    }

                content = self._html_to_markdown(str(article))

                if not content or len(content) < 100:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'Article extraction yielded {len(content) if content else 0} chars (min 100)',
                        'html': raw_html,
                    }

                return {
                    'title': title,
                    'author': author,
                    'date': date,
                    'description': description,
                    'content': content,
                }

            except requests.exceptions.HTTPError as e:
                status_code = e.response.status_code if e.response is not None else 0
                last_error = {
                    'error': True,
                    'reason': f'http_{status_code}',
                    'detail': str(e),
                    'html': raw_html,
                }
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return last_error

            except requests.exceptions.Timeout as e:
                last_error = {
                    'error': True,
                    'reason': 'timeout',
                    'detail': f'Request timed out for {url}: {e}',
                    'html': '',
                }
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return last_error

            except requests.exceptions.ConnectionError as e:
                last_error = {
                    'error': True,
                    'reason': 'connection_error',
                    'detail': f'Connection failed for {url}: {e}',
                    'html': '',
                }
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return last_error

            except requests.exceptions.RequestException as e:
                last_error = {
                    'error': True,
                    'reason': 'request_error',
                    'detail': str(e),
                    'html': raw_html,
                }
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return last_error

            except Exception as e:
                last_error = {
                    'error': True,
                    'reason': 'parse_error',
                    'detail': f'{type(e).__name__}: {e}',
                    'html': raw_html,
                }
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                else:
                    return last_error

        return last_error or {
            'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted', 'html': ''
        }

    def _extract_meta(self, soup, name):
        """Extract content from a <meta> tag by name or property."""
        tag = soup.find('meta', attrs={'property': name})
        if tag and tag.get('content'):
            return tag['content'].strip()
        tag = soup.find('meta', attrs={'name': name})
        if tag and tag.get('content'):
            return tag['content'].strip()
        return None

    def _extract_title(self, soup):
        """Extract title from <title> tag."""
        tag = soup.find('title')
        return tag.get_text(strip=True) if tag else None
