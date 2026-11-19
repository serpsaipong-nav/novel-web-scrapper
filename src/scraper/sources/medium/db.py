from scraper.core.db import connect as connect_db
import duckdb


class MediumDatabase:
    """DuckDB database manager for tracking Medium blog posts"""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS medium_posts (
        id INTEGER PRIMARY KEY,
        slug VARCHAR NOT NULL UNIQUE,
        username VARCHAR NOT NULL,
        url VARCHAR NOT NULL,
        title VARCHAR,
        author VARCHAR,
        description VARCHAR,
        publish_date DATE,
        updated_date DATE,
        categories VARCHAR,
        content_html TEXT,
        word_count INTEGER,
        char_count INTEGER,
        file_path VARCHAR,
        status VARCHAR DEFAULT 'pending',
        downloaded_at TIMESTAMP,
        in_obsidian BOOLEAN DEFAULT FALSE,
        moved_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS medium_sync_logs (
        id INTEGER PRIMARY KEY,
        synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        username VARCHAR,
        total_in_feed INTEGER,
        new_posts_found INTEGER,
        posts_downloaded INTEGER,
        posts_failed INTEGER,
        status VARCHAR
    );

    CREATE SEQUENCE IF NOT EXISTS medium_posts_id_seq;
    CREATE SEQUENCE IF NOT EXISTS medium_sync_logs_id_seq;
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

    def add_post(self, slug, username, url, title=None, author=None,
                 description=None, publish_date=None, updated_date=None,
                 categories=None, content_html=None):
        """Add a new Medium post (pending status)"""
        try:
            self.conn.execute("""
                INSERT INTO medium_posts (id, slug, username, url, title, author,
                    description, publish_date, updated_date, categories, content_html)
                VALUES (nextval('medium_posts_id_seq'), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, [slug, username, url, title, author, description,
                  publish_date, updated_date, categories, content_html])
            return True
        except duckdb.ConstraintException:
            return False

    def get_post(self, slug):
        """Get a single post by slug"""
        result = self.conn.execute(
            "SELECT * FROM medium_posts WHERE slug = ?", [slug]
        ).fetchone()
        if result:
            columns = [
                'id', 'slug', 'username', 'url', 'title', 'author',
                'description', 'publish_date', 'updated_date', 'categories',
                'content_html', 'word_count', 'char_count', 'file_path',
                'status', 'downloaded_at', 'in_obsidian', 'moved_at', 'created_at'
            ]
            return dict(zip(columns, result))
        return None

    def get_posts(self, status=None, username=None, limit=None):
        """Get posts, optionally filtered by status and/or username"""
        query = ("SELECT id, slug, username, url, title, author, publish_date, "
                 "status, file_path, in_obsidian FROM medium_posts")
        params = []
        conditions = []
        if status:
            conditions.append("status = ?")
            params.append(status)
        if username:
            conditions.append("username = ?")
            params.append(username)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY id"
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        results = self.conn.execute(query, params).fetchall()
        columns = ['id', 'slug', 'username', 'url', 'title', 'author',
                    'publish_date', 'status', 'file_path', 'in_obsidian']
        return [dict(zip(columns, row)) for row in results]

    def update_post(self, slug, **kwargs):
        """Update post fields"""
        valid_fields = [
            'title', 'author', 'description', 'publish_date', 'updated_date',
            'categories', 'content_html', 'word_count', 'char_count',
            'file_path', 'status', 'downloaded_at', 'in_obsidian', 'moved_at'
        ]
        updates = []
        values = []
        for field, value in kwargs.items():
            if field in valid_fields:
                updates.append(f"{field} = ?")
                values.append(value)
        if updates:
            values.append(slug)
            self.conn.execute(
                f"UPDATE medium_posts SET {', '.join(updates)} WHERE slug = ?",
                values
            )

    def get_counts(self, username=None):
        """Get status counts"""
        if username:
            results = self.conn.execute("""
                SELECT status, COUNT(*) FROM medium_posts
                WHERE username = ? GROUP BY status
            """, [username]).fetchall()
            total = self.conn.execute(
                "SELECT COUNT(*) FROM medium_posts WHERE username = ?",
                [username]
            ).fetchone()[0]
        else:
            results = self.conn.execute("""
                SELECT status, COUNT(*) FROM medium_posts GROUP BY status
            """).fetchall()
            total = self.conn.execute(
                "SELECT COUNT(*) FROM medium_posts"
            ).fetchone()[0]
        counts = {row[0]: row[1] for row in results}
        counts['total'] = total
        return counts

    def get_unmoved_posts(self):
        """Get downloaded posts not yet in Obsidian"""
        results = self.conn.execute("""
            SELECT id, slug, username, url, title, author, publish_date, file_path
            FROM medium_posts
            WHERE status = 'downloaded' AND in_obsidian = FALSE AND file_path IS NOT NULL
            ORDER BY id
        """).fetchall()
        columns = ['id', 'slug', 'username', 'url', 'title', 'author',
                    'publish_date', 'file_path']
        return [dict(zip(columns, row)) for row in results]

    def mark_moved(self, slugs):
        """Mark posts as moved to Obsidian"""
        if not slugs:
            return
        placeholders = ','.join(['?'] * len(slugs))
        self.conn.execute(f"""
            UPDATE medium_posts
            SET in_obsidian = TRUE, moved_at = CURRENT_TIMESTAMP
            WHERE slug IN ({placeholders})
        """, list(slugs))

    def reset_failed(self):
        """Reset failed posts to pending"""
        self.conn.execute("""
            UPDATE medium_posts SET status = 'pending' WHERE status = 'failed'
        """)
        return self.conn.execute(
            "SELECT COUNT(*) FROM medium_posts WHERE status = 'pending'"
        ).fetchone()[0]

    def add_sync_log(self, username, total_feed, new_found, downloaded, failed, status):
        """Add a sync log entry"""
        self.conn.execute("""
            INSERT INTO medium_sync_logs (id, username, total_in_feed, new_posts_found,
                                          posts_downloaded, posts_failed, status)
            VALUES (nextval('medium_sync_logs_id_seq'), ?, ?, ?, ?, ?, ?)
        """, [username, total_feed, new_found, downloaded, failed, status])
