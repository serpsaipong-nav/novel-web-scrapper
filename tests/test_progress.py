"""Bars appear only in a terminal; logged output keeps every per-item line."""
import io

from scraper.core.progress import progress, report


def test_without_a_terminal_every_line_is_printed(capsys):
    bar = progress(2, "Scraping", "post")
    report(bar, "[1/2] a... OK (10 words)")
    report(bar, "[2/2] b... FAILED (no content)", ok=False)
    bar.close()
    out = capsys.readouterr()
    assert out.out == "[1/2] a... OK (10 words)\n[2/2] b... FAILED (no content)\n"
    assert out.err == ""


def test_with_a_bar_only_failures_are_printed(capsys):
    screen = io.StringIO()
    bar = progress(2, "Scraping", "post", disable=False, file=screen)
    report(bar, "[1/2] a... OK (10 words)")
    report(bar, "[2/2] b... FAILED (no content)", ok=False)
    assert bar.n == 2
    bar.close()
    out = capsys.readouterr().out
    assert "FAILED" in out and "OK" not in out
    assert "2/2" in screen.getvalue()
