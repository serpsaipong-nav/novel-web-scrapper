"""HTML -> markdown pieces shared by the scrapers.

Tables get special care: sites such as Databricks omit the optional </tr> and </td> tags.
`html.parser` then nests every row inside the previous one, and a naive converter repeats
all later rows in each row (319 pages once grew to 82 GB). So we parse with lxml, only take
a row's own cells, skip rows owned by nested tables, and cap the column count.
"""
from bs4 import BeautifulSoup

MAX_TABLE_COLS = 64   # widest markdown table worth emitting; wider means malformed markup


def parse_fragment(html):
    """Parse an HTML fragment with lxml and return the node whose children are its top-level elements."""
    soup = BeautifulSoup(html, 'lxml')
    return soup.body or soup


class MarkdownTableMixin:
    """Provides _table_to_markdown(table, lines) for the scraper classes."""

    MAX_TABLE_COLS = MAX_TABLE_COLS

    def _table_to_markdown(self, table, lines):
        """Convert HTML table to markdown table"""
        rows = []
        for tr in table.find_all('tr'):
            # Skip rows owned by a nested table, or nested inside another row by a lenient parser
            if tr.find_parent('table') is not table or tr.find_parent('tr') is not None:
                continue
            cells = [td.get_text(strip=True).replace('|', '\\|').replace('\n', ' ')
                     for td in tr.find_all(['th', 'td'], recursive=False)]
            if cells:
                rows.append(cells)

        if not rows:
            return

        max_cols = min(max(len(r) for r in rows), self.MAX_TABLE_COLS)
        for row in rows:
            del row[max_cols:]
            while len(row) < max_cols:
                row.append('')

        lines.append('| ' + ' | '.join(rows[0]) + ' |')
        lines.append('| ' + ' | '.join(['---'] * max_cols) + ' |')
        for row in rows[1:]:
            lines.append('| ' + ' | '.join(row) + ' |')
