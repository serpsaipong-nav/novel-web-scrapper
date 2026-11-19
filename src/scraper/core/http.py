"""HTTP session factory shared by the scrapers."""
import requests

USER_AGENT = (
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
)


def make_session(**extra_headers):
    """requests.Session with the standard browser User-Agent plus any extra headers."""
    session = requests.Session()
    session.headers.update({'User-Agent': USER_AGENT, **extra_headers})
    return session
