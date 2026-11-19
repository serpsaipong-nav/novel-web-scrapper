from scraper.core.http import USER_AGENT, make_session


def test_make_session_sets_browser_user_agent_and_extras():
    s = make_session(Authorization="Bearer x", **{"Accept-Language": "en-US"})
    assert s.headers["User-Agent"] == USER_AGENT
    assert s.headers["Authorization"] == "Bearer x"
    assert s.headers["Accept-Language"] == "en-US"
