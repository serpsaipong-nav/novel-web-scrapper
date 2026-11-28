import os
import re
import time
import random
import threading
import unicodedata
from urllib.parse import urlparse
from pathlib import Path
import cloudscraper
from scraper.core.progress import say
from scraper.sources.novels.config import Config


class RateLimiter:
    """Per-host request pacing shared by all threads, with temporary backoff on 429/503."""

    _registry = {}
    _registry_lock = threading.Lock()
    BACKOFF_SECONDS = 60

    def __init__(self, rps):
        self.interval = 1.0 / max(rps, 0.01)
        self.next_at = 0.0
        self.backoff_until = 0.0
        self.lock = threading.Lock()

    @classmethod
    def for_host(cls, host, rps):
        with cls._registry_lock:
            if host not in cls._registry:
                cls._registry[host] = cls(rps)
            return cls._registry[host]

    def wait(self):
        with self.lock:
            now = time.monotonic()
            interval = self.interval * (2 if now < self.backoff_until else 1)
            slot = max(now, self.next_at)
            self.next_at = slot + interval * random.uniform(0.8, 1.2)
        if slot > now:
            time.sleep(slot - now)

    def penalize(self):
        with self.lock:
            self.backoff_until = time.monotonic() + self.BACKOFF_SECONDS


class NovelScraper:
    """Base scraper class with common functionality"""

    def __init__(self, config: Config):
        self.config = config
        self.output_dir = config.staging_dir
        self.scraper = cloudscraper.create_scraper(
            browser={
                'browser': 'chrome',
                'platform': 'darwin',
                'mobile': False
            }
        )
        self.scraper.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.5',
        })
        self.lock = threading.Lock()
        self._rate_limit_session()

    def _rate_limit_session(self):
        """Route every request on this session through the per-host RateLimiter."""
        send = self.scraper.request
        config = self.config

        def limited(method, url, *args, **kwargs):
            host = urlparse(url).netloc
            limiter = RateLimiter.for_host(host, config.requests_per_second(host))
            limiter.wait()
            response = send(method, url, *args, **kwargs)
            if response.status_code in (429, 503):
                say(f"  rate limited by {host} (HTTP {response.status_code}), slowing down for {RateLimiter.BACKOFF_SECONDS}s")
                limiter.penalize()
            return response

        self.scraper.request = limited

    def sanitize_filename(self, name):
        """Convert name to valid filename"""
        clean = re.sub(r'[<>:"/\\|?*]', '', name)
        clean = re.sub(r'\s+', ' ', clean).strip()
        return clean

    def to_title_case(self, name):
        """Convert to Title Case for folder names"""
        return ' '.join(word.capitalize() for word in name.split())

    def to_kebab_case(self, name):
        """Convert to kebab-case for tags"""
        clean = re.sub(r'[<>:"/\\|?*\']', '', name)
        clean = re.sub(r'\s+', '-', clean).strip().lower()
        return clean

    def get_folder_name(self, novel_name):
        """Get folder name in Title Case"""
        return self.to_title_case(self.sanitize_filename(novel_name))

    def get_chapter_filename(self, novel_name, chapter_num):
        """Get chapter filename: 0001 - Novel Name.md"""
        folder_name = self.get_folder_name(novel_name)
        return f"{chapter_num:04d} - {folder_name}.md"

    def get_wikilink_name(self, novel_name, chapter_num):
        """Get wikilink format: 0001 - Novel Name"""
        folder_name = self.get_folder_name(novel_name)
        return f"{chapter_num:04d} - {folder_name}"

    def get_index_wikilink_name(self, novel_name):
        folder_name = self.get_folder_name(novel_name)
        return f"{folder_name.replace(' ', '_')}_Index"

    # Sites inject their domain in stylized Unicode (𝓯𝓻𝓮𝓮𝙬𝓮𝙗𝙣𝒐𝒗𝒆𝓵.𝓬𝓸𝒎) to tag copied text.
    # Runs of math-alphanumeric/letterlike chars, dots and slashes, NFKC-normalized, then
    # checked against known source names.
    # Math alphanumerics, letterlike symbols, Latin-with-diacritics, fullwidth forms
    _STYLED = '\U0001D400-\U0001D7FF℀-⅏Ḁ-ỿ＀-￯'
    _STYLED_RUN = re.compile(rf'[{_STYLED}][{_STYLED}a-zA-ZЀ-ӿ̀-ͯ./()]*')
    _WATERMARK_SOURCES = re.compile(r'(f|\b)r?e+\W*web\W*novel|novel\W*bin|light\W*novel\W*translations|ranobes', re.I)
    _CONFUSABLES = str.maketrans('АВЕКМНОРСТХаеорсух', 'ABEKMHOPCTXaeopcyx')

    @classmethod
    def _plain(cls, text):
        # NFKD splits off combining marks (ṛ -> r + dot); drop them, then map Cyrillic look-alikes
        decomposed = unicodedata.normalize('NFKD', text)
        return ''.join(ch for ch in decomposed if not unicodedata.combining(ch)).translate(cls._CONFUSABLES)
    # "Find new updates on n(o)v/e/lbin": obfuscated sentence appended to a paragraph
    _UPDATE_TAG = re.compile(r'\s*\S*\s+\S*ew\s+upd\S*\s+on\s+\S+\s*$')

    def strip_watermarks(self, text):
        def drop(m):
            return '' if self._WATERMARK_SOURCES.search(self._plain(m.group(0))) else m.group(0)

        lines = []
        for line in text.split('\n'):
            cleaned = self._STYLED_RUN.sub(drop, line)
            if cleaned != line:
                cleaned = re.sub(r'(?<=\S) {2,}(?=\S)', ' ', cleaned)
            norm = re.sub(r'[^a-z]', '', self._plain(cleaned).lower())
            if self._WATERMARK_SOURCES.search(norm):
                cleaned = self._UPDATE_TAG.sub('', cleaned)
            lines.append(cleaned.rstrip() if cleaned != line else line)
        return '\n'.join(lines)

    NAV_MARKER = "<!-- nav-footer -->"

    def strip_nav_footer(self, content):
        pattern = re.compile(r'\n\n---\n\n' + re.escape(self.NAV_MARKER) + r'\n[^\n]*\n?$')
        return pattern.sub('', content).rstrip('\n')

    def build_nav_footer(self, novel_name, chapter_nums, i):
        index_wikilink = self.get_index_wikilink_name(novel_name)
        prev_link = (
            f"[[{self.get_wikilink_name(novel_name, chapter_nums[i-1])}|← Ch {chapter_nums[i-1]}]]"
            if i > 0 else "*(first)*"
        )
        next_link = (
            f"[[{self.get_wikilink_name(novel_name, chapter_nums[i+1])}|Ch {chapter_nums[i+1]} →]]"
            if i < len(chapter_nums) - 1 else "*(last)*"
        )
        index_link = f"[[{index_wikilink}|Index]]"
        return f"\n\n---\n\n{self.NAV_MARKER}\n{prev_link} | {index_link} | {next_link}\n"

    def update_chapter_navigation(self, novel_name, chapter_nums, target_dir=None, only=None):
        """Add/update prev/next/index nav footer on chapter files in target_dir.

        With `only`, rewrite just those chapters and their neighbours (whose
        prev/next links change) instead of every file.
        """
        folder_name = self.get_folder_name(novel_name)
        base = Path(target_dir) if target_dir else Path(self.output_dir)
        novel_dir = base / folder_name

        if not novel_dir.exists():
            return

        chapter_nums = sorted(chapter_nums)
        if only is not None:
            only = set(only)
            touch = set()
            for i, num in enumerate(chapter_nums):
                if num in only:
                    touch.update(j for j in (i - 1, i, i + 1) if 0 <= j < len(chapter_nums))
        for i, num in enumerate(chapter_nums):
            if only is not None and i not in touch:
                continue
            filepath = novel_dir / self.get_chapter_filename(novel_name, num)
            if not filepath.exists():
                continue
            content = filepath.read_text(encoding='utf-8')
            content = self.strip_nav_footer(content)
            content += self.build_nav_footer(novel_name, chapter_nums, i)
            filepath.write_text(content, encoding='utf-8')

    def save_chapter(self, novel_name, chapter_num, title, content):
        """Save chapter in Obsidian format"""
        folder_name = self.get_folder_name(novel_name)
        novel_dir = os.path.join(self.output_dir, folder_name)
        os.makedirs(novel_dir, exist_ok=True)

        filename = self.get_chapter_filename(novel_name, chapter_num)
        filepath = os.path.join(novel_dir, filename)

        tag_slug = self.to_kebab_case(novel_name)
        content = self.strip_watermarks(content)

        markdown_content = f"""---
tags:
  - book/novel
  - {tag_slug}
---

# {folder_name}

**Novel:** {folder_name}

**Chapter:** {chapter_num}

---

{content}
"""

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(markdown_content)

        return filepath, len(content)

    def create_index_file(self, novel_name, chapter_nums):
        """Create index file with links to all chapters"""
        folder_name = self.get_folder_name(novel_name)
        novel_dir = os.path.join(self.output_dir, folder_name)

        if not os.path.exists(novel_dir):
            return None

        tag_slug = self.to_kebab_case(novel_name)
        index_filename = f"{folder_name.replace(' ', '_')}_Index.md"
        index_filepath = os.path.join(novel_dir, index_filename)

        chapter_nums = sorted(chapter_nums)

        toc_lines = []
        for num in chapter_nums:
            wikilink = self.get_wikilink_name(novel_name, num)
            toc_lines.append(f"- [[{wikilink}|Chapter {num}]]")

        toc_content = '\n'.join(toc_lines)

        index_content = f"""---
tags:
  - book/novel
  - {tag_slug}
---

# {folder_name}

## Table of Contents

{toc_content}
"""

        with open(index_filepath, 'w', encoding='utf-8') as f:
            f.write(index_content)

        return index_filepath

    # Methods to override in subclasses
    def get_chapter_list(self, novel_slug):
        """Fetch chapter list from website. Returns list of dicts with 'num', 'url', 'title'"""
        raise NotImplementedError

    def scrape_chapter_by_url(self, url, retries=3):
        """Scrape a single chapter. Returns (title, content) or (None, None)"""
        raise NotImplementedError

    def get_novel_status(self, novel_slug):
        """Check if novel is completed. Returns 'ongoing', 'completed', or 'hiatus'"""
        return 'ongoing'

    def get_latest_chapter_num(self, novel_slug):
        """Get the latest available chapter number from website"""
        chapters = self.get_chapter_list(novel_slug)
        if chapters:
            return max(c['num'] for c in chapters)
        return 0
