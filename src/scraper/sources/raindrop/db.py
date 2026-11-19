import json
from scraper.core.db import connect as connect_db
import duckdb


class RaindropDatabase:
    """DuckDB database manager for tracking Raindrop bookmarks"""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS raindrop_bookmarks (
        id INTEGER PRIMARY KEY,
        raindrop_id BIGINT NOT NULL UNIQUE,
        url VARCHAR NOT NULL,
        title VARCHAR,
        domain VARCHAR,
        excerpt VARCHAR,
        note VARCHAR,
        author VARCHAR,
        tags VARCHAR,
        bookmark_type VARCHAR,
        raindrop_created TIMESTAMP,
        raindrop_updated TIMESTAMP,
        cover_url VARCHAR,
        word_count INTEGER,
        char_count INTEGER,
        file_path VARCHAR,
        status VARCHAR DEFAULT 'pending',
        routed_to VARCHAR,
        downloaded_at TIMESTAMP,
        error_reason VARCHAR,
        error_detail VARCHAR,
        error_html TEXT,
        in_obsidian BOOLEAN DEFAULT FALSE,
        moved_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS raindrop_sync_logs (
        id INTEGER PRIMARY KEY,
        synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        total_in_api INTEGER,
        new_bookmarks_found INTEGER,
        bookmarks_downloaded INTEGER,
        bookmarks_failed INTEGER,
        bookmarks_routed_medium INTEGER,
        status VARCHAR
    );

    CREATE SEQUENCE IF NOT EXISTS raindrop_bookmarks_id_seq;
    CREATE SEQUENCE IF NOT EXISTS raindrop_sync_logs_id_seq;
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

    def add_bookmark(self, raindrop_id, url, title=None, domain=None,
                     excerpt=None, note=None, tags=None, bookmark_type=None,
                     raindrop_created=None, raindrop_updated=None, cover_url=None):
        """Add a new bookmark (pending status)"""
        try:
            tags_str = json.dumps(tags) if tags else None
            self.conn.execute("""
                INSERT INTO raindrop_bookmarks (id, raindrop_id, url, title, domain,
                    excerpt, note, tags, bookmark_type, raindrop_created,
                    raindrop_updated, cover_url)
                VALUES (nextval('raindrop_bookmarks_id_seq'), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, [raindrop_id, url, title, domain, excerpt, note, tags_str,
                  bookmark_type, raindrop_created, raindrop_updated, cover_url])
            return True
        except duckdb.ConstraintException:
            return False

    def get_bookmark(self, raindrop_id):
        """Get a single bookmark by raindrop_id"""
        result = self.conn.execute(
            "SELECT * FROM raindrop_bookmarks WHERE raindrop_id = ?", [raindrop_id]
        ).fetchone()
        if result:
            columns = [
                'id', 'raindrop_id', 'url', 'title', 'domain', 'excerpt', 'note',
                'author', 'tags', 'bookmark_type', 'raindrop_created', 'raindrop_updated',
                'cover_url', 'word_count', 'char_count', 'file_path', 'status',
                'routed_to', 'error_reason', 'error_detail', 'error_html',
                'in_obsidian', 'moved_at', 'created_at'
            ]
            return dict(zip(columns, result))
        return None

    def get_bookmarks(self, status=None, limit=None):
        """Get bookmarks, optionally filtered by status"""
        query = "SELECT id, raindrop_id, url, title, domain, status, file_path, in_obsidian, routed_to FROM raindrop_bookmarks"
        params = []
        if status:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY id"
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        results = self.conn.execute(query, params).fetchall()
        columns = ['id', 'raindrop_id', 'url', 'title', 'domain', 'status', 'file_path', 'in_obsidian', 'routed_to']
        return [dict(zip(columns, row)) for row in results]

    def update_bookmark(self, raindrop_id, **kwargs):
        """Update bookmark fields"""
        valid_fields = [
            'title', 'author', 'word_count', 'char_count', 'file_path',
            'status', 'routed_to', 'downloaded_at', 'in_obsidian', 'moved_at',
            'error_reason', 'error_detail', 'error_html'
        ]
        updates = []
        values = []
        for field, value in kwargs.items():
            if field in valid_fields:
                updates.append(f"{field} = ?")
                values.append(value)
        if updates:
            values.append(raindrop_id)
            self.conn.execute(
                f"UPDATE raindrop_bookmarks SET {', '.join(updates)} WHERE raindrop_id = ?",
                values
            )

    def get_counts(self):
        """Get status counts"""
        results = self.conn.execute("""
            SELECT status, COUNT(*) FROM raindrop_bookmarks GROUP BY status
        """).fetchall()
        counts = {row[0]: row[1] for row in results}
        total = self.conn.execute("SELECT COUNT(*) FROM raindrop_bookmarks").fetchone()[0]
        counts['total'] = total
        return counts

    def get_unmoved_bookmarks(self):
        """Get downloaded bookmarks not yet in Obsidian"""
        results = self.conn.execute("""
            SELECT id, raindrop_id, url, title, domain, file_path
            FROM raindrop_bookmarks
            WHERE status = 'downloaded' AND in_obsidian = FALSE AND file_path IS NOT NULL
            ORDER BY id
        """).fetchall()
        columns = ['id', 'raindrop_id', 'url', 'title', 'domain', 'file_path']
        return [dict(zip(columns, row)) for row in results]

    def mark_moved(self, raindrop_ids):
        """Mark bookmarks as moved to Obsidian"""
        if not raindrop_ids:
            return
        placeholders = ','.join(['?'] * len(raindrop_ids))
        self.conn.execute(f"""
            UPDATE raindrop_bookmarks
            SET in_obsidian = TRUE, moved_at = CURRENT_TIMESTAMP
            WHERE raindrop_id IN ({placeholders})
        """, list(raindrop_ids))

    def reset_failed(self):
        """Reset failed bookmarks to pending and clear error fields"""
        self.conn.execute("""
            UPDATE raindrop_bookmarks
            SET status = 'pending', error_reason = NULL, error_detail = NULL, error_html = NULL
            WHERE status = 'failed'
        """)
        return self.conn.execute(
            "SELECT COUNT(*) FROM raindrop_bookmarks WHERE status = 'pending'"
        ).fetchone()[0]

    def get_failed_bookmarks(self, raindrop_id=None, limit=None):
        """Get failed bookmarks with error details"""
        query = """
            SELECT raindrop_id, url, title, domain, error_reason, error_detail, error_html
            FROM raindrop_bookmarks WHERE status = 'failed'
        """
        params = []
        if raindrop_id:
            query += " AND raindrop_id = ?"
            params.append(raindrop_id)
        query += " ORDER BY id"
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        results = self.conn.execute(query, params).fetchall()
        columns = ['raindrop_id', 'url', 'title', 'domain', 'error_reason', 'error_detail', 'error_html']
        return [dict(zip(columns, row)) for row in results]

    def add_sync_log(self, total_api, new_found, downloaded, failed, routed_medium, status):
        """Add a sync log entry"""
        self.conn.execute("""
            INSERT INTO raindrop_sync_logs (id, total_in_api, new_bookmarks_found,
                                            bookmarks_downloaded, bookmarks_failed,
                                            bookmarks_routed_medium, status)
            VALUES (nextval('raindrop_sync_logs_id_seq'), ?, ?, ?, ?, ?, ?)
        """, [total_api, new_found, downloaded, failed, routed_medium, status])
