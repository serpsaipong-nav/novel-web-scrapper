import re
import time
from xml.etree import ElementTree
import requests
from scraper.sources.docs.base import BaseSiteScraper, register_site


@register_site('claude-code')
class ClaudeCodeScraper(BaseSiteScraper):
    """Scraper for code.claude.com/docs/en using sitemap + raw .md endpoints"""

    SITE_KEY = 'claude-code'
    SITE_LABEL = 'Claude Code Docs'
    BASE_URL = 'https://code.claude.com/docs'
    SITEMAP_URL = 'https://code.claude.com/docs/sitemap.xml'
    LANG = 'en'

    def discover_pages(self):
        """Discover all English pages from sitemap + llms.txt (for completeness)"""
        print(f"Discovering Claude Code documentation pages ({self.LANG})...")

        seen = set()
        pages = []
        lang_prefix = f'{self.BASE_URL}/{self.LANG}/'

        # --- Primary: sitemap ---
        print(f"  Fetching sitemap: {self.SITEMAP_URL}")
        try:
            resp = self.session.get(self.SITEMAP_URL, timeout=30)
            resp.raise_for_status()
            root = ElementTree.fromstring(resp.content)
            ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
            for url_elem in root.findall('sm:url', ns):
                loc = url_elem.find('sm:loc', ns)
                if loc is None or not loc.text:
                    continue
                page_url = loc.text.strip()
                if not page_url.startswith(lang_prefix):
                    continue
                if page_url in seen:
                    continue
                seen.add(page_url)
                slug = page_url.replace(self.BASE_URL + '/', '').rstrip('/')
                pages.append({
                    'slug': slug,
                    'url': page_url + '.md',
                    'title': None,
                    'parent_path': self.LANG,
                })
            print(f"  Sitemap: {len(pages)} {self.LANG} pages")
        except requests.RequestException as e:
            print(f"  Sitemap error: {e}")

        # --- Supplemental: llms.txt (catches pages absent from sitemap, e.g. changelog) ---
        llms_url = f'{self.BASE_URL}/llms.txt'
        print(f"  Fetching llms.txt: {llms_url}")
        try:
            resp = self.session.get(llms_url, timeout=30)
            resp.raise_for_status()
            link_re = re.compile(r'\[([^\]]+)\]\((https://[^\)]+\.md)\)')
            extra = 0
            for line in resp.text.splitlines():
                for title, md_url in link_re.findall(line):
                    if not md_url.startswith(lang_prefix):
                        continue
                    # Normalise: strip .md to get canonical URL for dedup
                    canonical = md_url[:-3] if md_url.endswith('.md') else md_url
                    if canonical in seen:
                        continue
                    seen.add(canonical)
                    slug = canonical.replace(self.BASE_URL + '/', '').rstrip('/')
                    pages.append({
                        'slug': slug,
                        'url': md_url,
                        'title': title,
                        'parent_path': self.LANG,
                    })
                    extra += 1
            if extra:
                print(f"  llms.txt: +{extra} extra pages not in sitemap")
        except requests.RequestException as e:
            print(f"  llms.txt error (non-fatal): {e}")

        print(f"  Total: {len(pages)} pages")
        return pages

    def fetch_page_content(self, url, slug, retries=3):
        """Fetch raw markdown from .md URL and clean up MDX components"""
        for attempt in range(retries):
            try:
                resp = self.session.get(url, timeout=30)
                resp.raise_for_status()

                raw = resp.text

                # Strip the llms.txt preamble block that appears at the top of each page
                # Format: "> ## Documentation Index\n> Fetch ...\n"
                raw = re.sub(r'^>\s*##\s*Documentation Index.*?(?=\n#|\Z)', '', raw,
                             flags=re.DOTALL)

                # Convert callout components to Obsidian callout syntax
                for tag, callout_type in [('Info', 'NOTE'), ('Tip', 'TIP'),
                                          ('Warning', 'WARNING'), ('Caution', 'WARNING')]:
                    raw = re.sub(
                        rf'<{tag}>\s*(.*?)\s*</{tag}>',
                        lambda m, ct=callout_type: '> [!' + ct + ']\n' + '\n'.join(
                            '> ' + l for l in m.group(1).strip().splitlines()
                        ),
                        raw, flags=re.DOTALL
                    )

                # Convert <Accordion title="X"> content </Accordion> to ### X\ncontent
                raw = re.sub(
                    r'<Accordion\s+[^>]*title="([^"]+)"[^>]*>\s*(.*?)\s*</Accordion>',
                    lambda m: f'### {m.group(1)}\n\n{m.group(2).strip()}',
                    raw, flags=re.DOTALL
                )

                # Convert <Tab title="X"> content </Tab> to #### X\ncontent
                raw = re.sub(
                    r'<Tab\s+[^>]*title="([^"]+)"[^>]*>\s*(.*?)\s*</Tab>',
                    lambda m: f'#### {m.group(1)}\n\n{m.group(2).strip()}',
                    raw, flags=re.DOTALL
                )

                # Strip remaining MDX container tags (keep inner content)
                for tag in ['Tabs', 'AccordionGroup', 'CardGroup', 'Card', 'Steps',
                            'Step', 'Note', 'Frame']:
                    raw = re.sub(rf'</?{tag}(?:\s[^>]*)?\s*/?>', '', raw)

                # Strip any remaining unknown JSX-style tags (single-line self-closing or open/close)
                raw = re.sub(r'<[A-Z][A-Za-z]*(?:\s[^>]*)?\s*/>', '', raw)
                raw = re.sub(r'</[A-Z][A-Za-z]*>', '', raw)
                raw = re.sub(r'<[A-Z][A-Za-z]*(?:\s[^>]*)?>', '', raw)

                # Collapse excessive blank lines
                raw = re.sub(r'\n{3,}', '\n\n', raw)
                content = raw.strip()

                if not content or len(content) < 20:
                    return {
                        'error': True,
                        'reason': 'no_content',
                        'detail': f'Content too short ({len(content)} chars) for {slug}',
                    }

                # Extract title from first # heading
                title = None
                for line in content.splitlines():
                    line = line.strip()
                    if line.startswith('# '):
                        title = line[2:].strip()
                        break
                if not title:
                    title = slug.split('/')[-1].replace('-', ' ').title()

                return {'title': title, 'content': content}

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

        return {'error': True, 'reason': 'unknown', 'detail': 'All retries exhausted'}
