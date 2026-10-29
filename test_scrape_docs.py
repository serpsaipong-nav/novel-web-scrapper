#!/usr/bin/env python3
"""
Regression tests for scrape_docs.py HTML table conversion.

Databricks docs omit the optional </tr> and </td> tags. Python's html.parser
nested every row inside the previous one, so each markdown row repeated all
later rows: 319 pages grew to 82 GB (one release-notes page was 2 GB).

Run: .venv/bin/python -m unittest test_scrape_docs
"""

import unittest

from scrape_docs import BaseSiteScraper


class _Converter(BaseSiteScraper):
    """Minimal concrete scraper so the shared converter can run offline"""

    def discover_pages(self):
        return []

    def fetch_page_content(self, url, slug, retries=3):
        return {}


def _table_lines(md):
    return [line for line in md.split('\n') if line.startswith('|')]


class TableToMarkdownTests(unittest.TestCase):

    def setUp(self):
        self.converter = _Converter()

    def test_omitted_closing_tags_keep_one_row_per_tr(self):
        """Rows without </tr></td> (as Databricks serves them) must not absorb later rows"""
        rows = ''.join(f'<tr><td>group{i}<td>artifact{i}<td>1.{i}.0' for i in range(200))
        html = f'<table><thead><tr><th>Group ID<th>Artifact ID<th>Version<tbody>{rows}</table>'

        lines = _table_lines(self.converter._html_to_markdown(html))

        self.assertEqual(len(lines), 202)  # header + separator + 200 rows
        self.assertEqual(lines[0], '| Group ID | Artifact ID | Version |')
        self.assertEqual(lines[2], '| group0 | artifact0 | 1.0.0 |')
        self.assertEqual(lines[-1], '| group199 | artifact199 | 1.199.0 |')

    def test_nested_table_rows_stay_out_of_outer_table(self):
        """A table inside a cell must not add its rows or cells to the outer table"""
        html = ('<table><tr><th>Name<th>Details</tr>'
                '<tr><td>a<td><table><tr><td>x<td>y</tr><tr><td>z<td>w</tr></table></tr>'
                '<tr><td>b<td>plain</tr></table>')

        lines = _table_lines(self.converter._html_to_markdown(html))

        self.assertEqual(lines[0], '| Name | Details |')
        self.assertEqual(len(lines), 4)  # header + separator + 2 outer rows
        self.assertTrue(all(line.count(' | ') == 1 for line in lines if '---' not in line))

    def test_column_count_is_capped(self):
        """Malformed markup can't produce a table wider than MAX_TABLE_COLS"""
        width = BaseSiteScraper.MAX_TABLE_COLS + 50
        cells = ''.join(f'<td>c{i}</td>' for i in range(width))
        html = f'<table><tr>{cells}</tr><tr><td>short</td></tr></table>'

        lines = _table_lines(self.converter._html_to_markdown(html))

        self.assertEqual(lines[1].count('---'), BaseSiteScraper.MAX_TABLE_COLS)


if __name__ == '__main__':
    unittest.main()
