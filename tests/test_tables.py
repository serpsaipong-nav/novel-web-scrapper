"""Table conversion must be safe for every source.

Databricks docs omit the optional </tr> and </td> tags; html.parser nested each row inside the
previous one and each markdown row repeated all later rows (319 pages grew to 82 GB, one page 2 GB).
"""
import pytest

from conftest import SOURCES, build_converter


def _table_lines(md):
    return [line for line in md.split('\n') if line.startswith('|')]


def _convert(source, html):
    scraper, arg = build_converter(source, html)
    return scraper._html_to_markdown(arg), scraper


@pytest.mark.parametrize("source", SOURCES)
def test_omitted_closing_tags_keep_one_row_per_tr(source):
    rows = ''.join(f'<tr><td>group{i}<td>artifact{i}<td>1.{i}.0' for i in range(200))
    md, _ = _convert(source, f'<table><thead><tr><th>Group ID<th>Artifact ID<th>Version<tbody>{rows}</table>')
    lines = _table_lines(md)
    assert len(md) < 100_000                      # was ~105 MB before the fix
    assert len(lines) == 202                      # header + separator + 200 rows
    assert lines[0] == '| Group ID | Artifact ID | Version |'
    assert lines[2] == '| group0 | artifact0 | 1.0.0 |'
    assert lines[-1] == '| group199 | artifact199 | 1.199.0 |'


@pytest.mark.parametrize("source", SOURCES)
def test_nested_table_rows_stay_out_of_outer_table(source):
    html = ('<table><tr><th>Name<th>Details</tr>'
            '<tr><td>a<td><table><tr><td>x<td>y</tr><tr><td>z<td>w</tr></table></tr>'
            '<tr><td>b<td>plain</tr></table>')
    lines = _table_lines(_convert(source, html)[0])
    assert lines[0] == '| Name | Details |'
    assert len(lines) == 4                        # header + separator + 2 outer rows


@pytest.mark.parametrize("source", SOURCES)
def test_column_count_is_capped(source):
    md, scraper = _convert(source, '')
    width = scraper.MAX_TABLE_COLS + 50
    cells = ''.join(f'<td>c{i}</td>' for i in range(width))
    md, _ = _convert(source, f'<table><tr>{cells}</tr><tr><td>short</td></tr></table>')
    assert _table_lines(md)[1].count('---') == scraper.MAX_TABLE_COLS


@pytest.mark.parametrize("source", SOURCES)
def test_multiline_cell_text_stays_on_one_row(source):
    md, _ = _convert(source, '<table><tr><th>A<th>B</tr><tr><td>line one\nline two<td>x</tr></table>')
    assert '| line one line two | x |' in md
