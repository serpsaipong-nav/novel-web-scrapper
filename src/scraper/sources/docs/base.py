import re
from abc import ABC, abstractmethod
from scraper.core.markdown import MarkdownTableMixin
from scraper.core.http import make_session
from bs4 import BeautifulSoup


SITE_SCRAPERS = {}


def register_site(key):
    """Decorator to register a site scraper class"""
    def decorator(cls):
        SITE_SCRAPERS[key] = cls
        return cls
    return decorator


class BaseSiteScraper(MarkdownTableMixin, ABC):
    """Abstract base class for documentation site scrapers"""

    SITE_KEY = ''
    SITE_LABEL = ''
    BASE_URL = ''


    def __init__(self):
        self.session = make_session()

    @abstractmethod
    def discover_pages(self):
        """Discover all pages. Returns list of dicts: {slug, url, title, parent_path}"""
        pass

    @abstractmethod
    def fetch_page_content(self, url, slug, retries=3):
        """Fetch and convert a single page. Returns {title, content} or {error, reason, detail}"""
        pass

    def base_tags(self, page):
        """Return the base tag list for a page. Override to change per-site."""
        return ['clippings', 'documentation', self.SITE_KEY]

    def extra_tags(self, page):
        """Return additional tags appended after base_tags. Override for site-specific tags."""
        return []

    def slug_to_file_parts(self, slug):
        """Convert a slug to path components for file storage. Override to reshape paths."""
        return slug.split('/')

    # -------------------------------------------------------------------------
    # HTML to Markdown conversion
    # -------------------------------------------------------------------------

    def _html_to_markdown(self, html):
        """Convert body HTML string to markdown"""
        soup = BeautifulSoup(html, 'lxml')

        # Strip nav/sidebar/TOC/footer (keep header — may contain page title inside content)
        for tag in soup.find_all(['nav', 'footer', 'aside', 'script', 'style', 'noscript', 'svg']):
            tag.decompose()

        # Strip elements whose primary role is navigation/sidebar/toc
        # Use exact class matching to avoid stripping content elements with utility classes
        for el in soup.find_all(True):
            classes = (el.attrs or {}).get('class', [])
            # Only strip if a class IS the navigation element (not just contains substring)
            exact_skip = {'sidebar', 'toc', 'table-of-contents', 'breadcrumb',
                          'breadcrumbs', 'pagination', 'site-navigation'}
            if any(c.lower() in exact_skip for c in classes):
                el.decompose()

        lines = []
        for child in soup.children:
            if hasattr(child, 'name') and child.name:
                self._process_element(child, lines)
            elif child.string and child.string.strip():
                lines.append(child.string.strip())

        text = '\n'.join(lines)
        text = re.sub(r'\n{3,}', '\n\n', text)
        return text.strip()

    def _process_element(self, elem, lines, depth=0):
        """Recursively process HTML elements to markdown"""
        if elem.name is None:
            text = elem.string
            if text and text.strip():
                lines.append(text.strip())
            return

        tag = elem.name.lower() if elem.name else ''

        skip_tags = {'script', 'style', 'nav', 'footer', 'iframe', 'noscript', 'svg'}
        if tag in skip_tags:
            return

        skip_classes = {'share', 'social', 'sidebar', 'related', 'comment', 'newsletter',
                        'cta', 'breadcrumb', 'breadcrumbs', 'pagination', 'site-navigation'}
        elem_class_list = [c.lower() for c in (elem.attrs or {}).get('class', [])]
        if any(c in skip_classes for c in elem_class_list):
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

        elif tag == 'blockquote':
            # Check for admonitions (Snowflake/GitBook use various patterns)
            admonition_type = self._detect_admonition(elem)
            if admonition_type:
                text = elem.get_text(strip=True)
                if text:
                    # Remove the admonition label from text if present
                    for label in ['Note', 'Warning', 'Important', 'Tip', 'Caution', 'Info']:
                        if text.startswith(label):
                            text = text[len(label):].lstrip(':').strip()
                            break
                    lines.append('')
                    lines.append(f'> [!{admonition_type}]')
                    for line in text.split('\n'):
                        line = line.strip()
                        if line:
                            lines.append(f'> {line}')
                    lines.append('')
            else:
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
            self._process_list(elem, lines, depth=0, ordered=(tag == 'ol'))
            lines.append('')

        elif tag == 'pre':
            code = elem.find('code')
            if code:
                lang = ''
                for cls in (code.attrs or {}).get('class', []):
                    if cls.startswith('language-'):
                        lang = cls.replace('language-', '')
                        break
                    elif cls.startswith('lang-'):
                        lang = cls.replace('lang-', '')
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
            if src:
                lines.append(f'![{alt}]({src})')

        elif tag == 'figure':
            img = elem.find('img')
            if img:
                src = img.get('src', '')
                alt = img.get('alt', '')
                if src:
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

        elif tag in ('div', 'section', 'article', 'main', 'header', 'span', 'a', 'details', 'summary'):
            for child in elem.children:
                if hasattr(child, 'name') and child.name:
                    self._process_element(child, lines, depth + 1)
                elif child.string and child.string.strip():
                    lines.append(child.string.strip())

        elif tag == 'dl':
            # Definition lists
            lines.append('')
            for child in elem.children:
                if not hasattr(child, 'name'):
                    continue
                if child.name == 'dt':
                    text = child.get_text(strip=True)
                    if text:
                        lines.append(f'**{text}**')
                elif child.name == 'dd':
                    text = self._inline_to_markdown(child)
                    if text.strip():
                        lines.append(f': {text.strip()}')
            lines.append('')

        else:
            for child in elem.children:
                if hasattr(child, 'name') and child.name:
                    self._process_element(child, lines, depth + 1)
                elif child.string and child.string.strip():
                    lines.append(child.string.strip())

    def _process_list(self, elem, lines, depth=0, ordered=False):
        """Process nested lists with proper indentation"""
        indent = '  ' * depth
        for i, li in enumerate(elem.find_all('li', recursive=False)):
            # Get direct text content (not nested lists)
            text_parts = []
            nested_list = None
            for child in li.children:
                if hasattr(child, 'name') and child.name in ('ul', 'ol'):
                    nested_list = child
                elif hasattr(child, 'name') and child.name:
                    inline = self._inline_to_markdown(child)
                    if inline.strip():
                        text_parts.append(inline.strip())
                elif child.string and child.string.strip():
                    text_parts.append(child.string.strip())

            text = ' '.join(text_parts)
            if not text:
                text = self._inline_to_markdown(li)
                # Remove any nested list text that got included
                if nested_list:
                    nested_text = nested_list.get_text()
                    text = text.replace(nested_text, '').strip()

            if text.strip():
                prefix = f"{i+1}." if ordered else '-'
                lines.append(f"{indent}{prefix} {text.strip()}")

            if nested_list:
                self._process_list(nested_list, lines, depth=depth+1,
                                   ordered=(nested_list.name == 'ol'))

    def _detect_admonition(self, elem):
        """Detect if a blockquote is an admonition and return its type"""
        classes = ' '.join((elem.attrs or {}).get('class', [])).lower()
        text = elem.get_text(strip=True)[:50].lower()

        admonition_map = {
            'note': 'NOTE', 'info': 'NOTE', 'information': 'NOTE',
            'warning': 'WARNING', 'warn': 'WARNING', 'caution': 'WARNING',
            'important': 'IMPORTANT', 'danger': 'WARNING',
            'tip': 'TIP', 'hint': 'TIP',
        }

        for key, value in admonition_map.items():
            if key in classes:
                return value

        # Check for text-based admonitions (e.g., "Note:", "Warning:")
        for key, value in admonition_map.items():
            if text.startswith(key + ':') or text.startswith(key + ' '):
                return value

        return None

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
                if src:
                    parts.append(f'![{alt}]({src})')
            elif child.name in ('ul', 'ol'):
                # Skip nested lists in inline context
                continue
            else:
                text = child.get_text()
                if text:
                    parts.append(text)
        return ''.join(parts)
