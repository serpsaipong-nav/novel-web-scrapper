"""Short lines inside the story container are part of the chapter."""
from types import SimpleNamespace

from scraper.sources.novels.sites.lightnovelstranslations import LightNovelTranslationsScraper

STORY = 'A paragraph of the story that is comfortably longer than the length filter.'


def _scrape(html):
    scraper = LightNovelTranslationsScraper.__new__(LightNovelTranslationsScraper)
    scraper.config = SimpleNamespace(max_retries=1)
    response = SimpleNamespace(status_code=200, content=html.encode())
    scraper.scraper = SimpleNamespace(get=lambda url, timeout: response)
    return scraper.scrape_chapter_by_url('https://lightnovelstranslations.com/novel/x/chapter-1/')


def test_short_lines_in_text_story_are_kept():
    _, content = _scrape(f'<div class="text_story"><p>{STORY}</p><p>「Hmm?」</p><p> </p></div>')
    assert content == f'{STORY}\n\n「Hmm?」'


def test_generic_container_still_drops_short_lines():
    _, content = _scrape(f'<article><p>{STORY}</p><p>Home</p></article>')
    assert content == STORY
