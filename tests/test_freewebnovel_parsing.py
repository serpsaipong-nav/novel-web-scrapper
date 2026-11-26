"""Chapter text must come from the article body only, not the surrounding page."""
from types import SimpleNamespace

from scraper.sources.novels.sites.freewebnovel import FreeWebNovelScraper

STORY_1 = 'The first paragraph of the story, long enough to pass the length filter.'
STORY_2 = 'The second paragraph of the story, also long enough to be kept in the text.'
ARROWS = 'Use arrow keys (or A / D) to PREV/NEXT chapter'
RULES = 'Please read these rules before posting. By submitting a comment, you agree.'


def _scrape(html):
    scraper = FreeWebNovelScraper.__new__(FreeWebNovelScraper)
    scraper.config = SimpleNamespace(max_retries=1)
    response = SimpleNamespace(status_code=200, content=html.encode())
    scraper.scraper = SimpleNamespace(get=lambda url, timeout: response)
    return scraper.scrape_chapter_by_url('https://freewebnovel.com/novel/x/chapter-1')


def test_text_outside_article_is_dropped():
    _, content = _scrape(f'''
        <div class="wp"><div class="txt"><div id="article"><p>{STORY_1}</p><p>{STORY_2}</p></div></div>
        <p>{ARROWS}</p></div>
        <div id="comments-section"><div class="comment-rules-dialog"><p>{RULES}</p></div></div>''')
    assert content == f'{STORY_1}\n\n{STORY_2}'


def test_short_lines_in_article_are_kept():
    _, content = _scrape(
        f'<div id="article"><p>{STORY_1}</p><p>He sighed.</p><p> </p><p>{STORY_2}</p></div>')
    assert content == f'{STORY_1}\n\nHe sighed.\n\n{STORY_2}'


def test_title_is_the_chapter_title_not_the_novel_name():
    title, _ = _scrape(
        f'<h1 class="tit">Some Novel</h1><span class="chapter">Chapter 1 Start</span>'
        f'<div id="article"><p>{STORY_1}</p><p>{STORY_2}</p></div>')
    assert title == 'Chapter 1 Start'


def test_page_without_article_still_parses():
    _, content = _scrape(f'<div><p>{STORY_1}</p><p>{STORY_2}</p></div>')
    assert content == f'{STORY_1}\n\n{STORY_2}'


def test_like_widget_text_is_dropped():
    _, content = _scrape(f'<div id="article"><p>{STORY_1}</p><p>{STORY_2}</p><p>LikeLoading...</p></div>')
    assert content == f'{STORY_1}\n\n{STORY_2}'
