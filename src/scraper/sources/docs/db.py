from scraper.core.db import connect as connect_db
import duckdb


class DocsDatabase:
    """DuckDB database manager for tracking documentation pages"""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS doc_pages (
        id INTEGER PRIMARY KEY,
        site VARCHAR NOT NULL,
        slug VARCHAR NOT NULL,
        url VARCHAR NOT NULL,
        title VARCHAR,
        parent_path VARCHAR,
        word_count INTEGER,
        char_count INTEGER,
        file_path VARCHAR,
        status VARCHAR DEFAULT 'pending',
        error_reason VARCHAR,
        error_detail VARCHAR,
        downloaded_at TIMESTAMP,
        in_obsidian BOOLEAN DEFAULT FALSE,
        moved_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(site, slug)
    );

    CREATE TABLE IF NOT EXISTS doc_sync_logs (
        id INTEGER PRIMARY KEY,
        synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        site VARCHAR,
        total_discovered INTEGER,
        new_pages_found INTEGER,
        pages_downloaded INTEGER,
        pages_failed INTEGER,
        status VARCHAR
    );

    CREATE SEQUENCE IF NOT EXISTS doc_pages_id_seq;
    CREATE SEQUENCE IF NOT EXISTS doc_sync_logs_id_seq;
    """

    def __init__(self, db_path):
        self.db_path = db_path
        self.conn = None

    def connect(self):
        """Connect to database and initialize schema"""
        self.conn = connect_db(self.db_path)
        for statement in self.SCHEMA.split(';'):
            statement = statement.strip()
            if statement:
                try:
                    self.conn.execute(statement)
                except Exception:
                    pass
        return self

    def close(self):
        """Close database connection"""
        if self.conn:
            self.conn.close()
            self.conn = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def add_page(self, site, slug, url, title=None, parent_path=None):
        """Add a new page (pending status). Returns True if added, False if duplicate."""
        try:
            self.conn.execute("""
                INSERT INTO doc_pages (id, site, slug, url, title, parent_path)
                VALUES (nextval('doc_pages_id_seq'), ?, ?, ?, ?, ?)
            """, [site, slug, url, title, parent_path])
            return True
        except duckdb.ConstraintException:
            return False

    def get_pages(self, site=None, status=None, limit=None, slug=None, slug_prefix=None):
        """Get pages, optionally filtered by site and/or status"""
        query = "SELECT id, site, slug, url, title, parent_path, status, file_path, in_obsidian FROM doc_pages"
        conditions = []
        params = []
        if site:
            conditions.append("site = ?")
            params.append(site)
        if status:
            conditions.append("status = ?")
            params.append(status)
        if slug:
            conditions.append("slug = ?")
            params.append(slug)
        if slug_prefix:
            conditions.append("slug LIKE ?")
            params.append(slug_prefix.rstrip('/') + '/%')
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id"
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        results = self.conn.execute(query, params).fetchall()
        columns = ['id', 'site', 'slug', 'url', 'title', 'parent_path', 'status', 'file_path', 'in_obsidian']
        return [dict(zip(columns, row)) for row in results]

    def update_page(self, site, slug, **kwargs):
        """Update page fields"""
        valid_fields = [
            'title', 'word_count', 'char_count', 'file_path',
            'status', 'downloaded_at', 'in_obsidian', 'moved_at',
            'error_reason', 'error_detail'
        ]
        updates = []
        values = []
        for field, value in kwargs.items():
            if field in valid_fields:
                updates.append(f"{field} = ?")
                values.append(value)
        if updates:
            values.extend([site, slug])
            self.conn.execute(
                f"UPDATE doc_pages SET {', '.join(updates)} WHERE site = ? AND slug = ?",
                values
            )

    def get_counts(self, site=None):
        """Get status counts"""
        query = "SELECT status, COUNT(*) FROM doc_pages"
        params = []
        if site:
            query += " WHERE site = ?"
            params.append(site)
        query += " GROUP BY status"
        results = self.conn.execute(query, params).fetchall()
        counts = {row[0]: row[1] for row in results}

        total_query = "SELECT COUNT(*) FROM doc_pages"
        if site:
            total_query += " WHERE site = ?"
        total = self.conn.execute(total_query, params).fetchone()[0]
        counts['total'] = total
        return counts

    def get_unmoved_pages(self, site=None):
        """Get downloaded pages not yet in Obsidian"""
        query = """
            SELECT id, site, slug, url, title, file_path
            FROM doc_pages
            WHERE status = 'downloaded' AND in_obsidian = FALSE AND file_path IS NOT NULL
        """
        params = []
        if site:
            query += " AND site = ?"
            params.append(site)
        query += " ORDER BY id"
        results = self.conn.execute(query, params).fetchall()
        columns = ['id', 'site', 'slug', 'url', 'title', 'file_path']
        return [dict(zip(columns, row)) for row in results]

    def mark_moved(self, site, slugs):
        """Mark pages as moved to Obsidian"""
        if not slugs:
            return
        placeholders = ','.join(['?'] * len(slugs))
        self.conn.execute(f"""
            UPDATE doc_pages
            SET in_obsidian = TRUE, moved_at = CURRENT_TIMESTAMP
            WHERE site = ? AND slug IN ({placeholders})
        """, [site] + list(slugs))

    def reset_failed(self, site=None, force=False):
        """Reset failed (or all downloaded) pages to pending"""
        statuses = "('failed', 'downloaded')" if force else "('failed',)"
        query = f"UPDATE doc_pages SET status = 'pending', error_reason = NULL, error_detail = NULL WHERE status IN {statuses}"
        params = []
        if site:
            query += " AND site = ?"
            params.append(site)
        self.conn.execute(query, params)
        count_query = "SELECT COUNT(*) FROM doc_pages WHERE status = 'pending'"
        if site:
            count_query += " AND site = ?"
        return self.conn.execute(count_query, params).fetchone()[0]

    def add_sync_log(self, site, total_discovered, new_found, downloaded, failed, status):
        """Add a sync log entry"""
        self.conn.execute("""
            INSERT INTO doc_sync_logs (id, site, total_discovered, new_pages_found,
                                       pages_downloaded, pages_failed, status)
            VALUES (nextval('doc_sync_logs_id_seq'), ?, ?, ?, ?, ?, ?)
        """, [site, total_discovered, new_found, downloaded, failed, status])
