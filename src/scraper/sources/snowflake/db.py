from scraper.core.db import connect as connect_db
import duckdb


class SnowflakeDatabase:
    """DuckDB database manager for tracking Snowflake blog posts"""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS snowflake_posts (
        id INTEGER PRIMARY KEY,
        slug VARCHAR NOT NULL UNIQUE,
        url VARCHAR NOT NULL,
        title VARCHAR,
        author VARCHAR,
        publish_date DATE,
        categories VARCHAR,
        word_count INTEGER,
        char_count INTEGER,
        file_path VARCHAR,
        status VARCHAR DEFAULT 'pending',
        downloaded_at TIMESTAMP,
        in_obsidian BOOLEAN DEFAULT FALSE,
        moved_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS snowflake_sync_logs (
        id INTEGER PRIMARY KEY,
        synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        total_in_sitemap INTEGER,
        new_posts_found INTEGER,
        posts_downloaded INTEGER,
        posts_failed INTEGER,
        status VARCHAR
    );

    CREATE SEQUENCE IF NOT EXISTS snowflake_posts_id_seq;
    CREATE SEQUENCE IF NOT EXISTS snowflake_sync_logs_id_seq;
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

    def add_post(self, slug, url):
        """Add a new post (pending status)"""
        try:
            self.conn.execute("""
                INSERT INTO snowflake_posts (id, slug, url)
                VALUES (nextval('snowflake_posts_id_seq'), ?, ?)
            """, [slug, url])
            return True
        except duckdb.ConstraintException:
            return False

    def get_post(self, slug):
        """Get a single post by slug"""
        result = self.conn.execute(
            "SELECT * FROM snowflake_posts WHERE slug = ?", [slug]
        ).fetchone()
        if result:
            columns = [
                'id', 'slug', 'url', 'title', 'author', 'publish_date',
                'categories', 'word_count', 'char_count', 'file_path',
                'status', 'downloaded_at', 'in_obsidian', 'moved_at', 'created_at'
            ]
            return dict(zip(columns, result))
        return None

    def get_posts(self, status=None, limit=None):
        """Get posts, optionally filtered by status"""
        query = "SELECT id, slug, url, title, author, publish_date, status, file_path, in_obsidian FROM snowflake_posts"
        params = []
        if status:
            query += " WHERE status = ?"
            params.append(status)
        query += " ORDER BY id"
        if limit:
            query += " LIMIT ?"
            params.append(limit)
        results = self.conn.execute(query, params).fetchall()
        columns = ['id', 'slug', 'url', 'title', 'author', 'publish_date', 'status', 'file_path', 'in_obsidian']
        return [dict(zip(columns, row)) for row in results]

    def update_post(self, slug, **kwargs):
        """Update post fields"""
        valid_fields = [
            'title', 'author', 'publish_date', 'categories', 'word_count',
            'char_count', 'file_path', 'status', 'downloaded_at', 'in_obsidian', 'moved_at'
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
                f"UPDATE snowflake_posts SET {', '.join(updates)} WHERE slug = ?",
                values
            )

    def get_counts(self):
        """Get status counts"""
        results = self.conn.execute("""
            SELECT status, COUNT(*) FROM snowflake_posts GROUP BY status
        """).fetchall()
        counts = {row[0]: row[1] for row in results}
        total = self.conn.execute("SELECT COUNT(*) FROM snowflake_posts").fetchone()[0]
        counts['total'] = total
        return counts

    def get_unmoved_posts(self):
        """Get downloaded posts not yet in Obsidian"""
        results = self.conn.execute("""
            SELECT id, slug, url, title, author, publish_date, file_path
            FROM snowflake_posts
            WHERE status = 'downloaded' AND in_obsidian = FALSE AND file_path IS NOT NULL
            ORDER BY id
        """).fetchall()
        columns = ['id', 'slug', 'url', 'title', 'author', 'publish_date', 'file_path']
        return [dict(zip(columns, row)) for row in results]

    def mark_moved(self, slugs):
        """Mark posts as moved to Obsidian"""
        if not slugs:
            return
        placeholders = ','.join(['?'] * len(slugs))
        self.conn.execute(f"""
            UPDATE snowflake_posts
            SET in_obsidian = TRUE, moved_at = CURRENT_TIMESTAMP
            WHERE slug IN ({placeholders})
        """, list(slugs))

    def reset_failed(self):
        """Reset failed posts to pending"""
        self.conn.execute("""
            UPDATE snowflake_posts SET status = 'pending' WHERE status = 'failed'
        """)
        return self.conn.execute(
            "SELECT COUNT(*) FROM snowflake_posts WHERE status = 'pending'"
        ).fetchone()[0]

    def add_sync_log(self, total_sitemap, new_found, downloaded, failed, status):
        """Add a sync log entry"""
        self.conn.execute("""
            INSERT INTO snowflake_sync_logs (id, total_in_sitemap, new_posts_found,
                                             posts_downloaded, posts_failed, status)
            VALUES (nextval('snowflake_sync_logs_id_seq'), ?, ?, ?, ?, ?)
        """, [total_sitemap, new_found, downloaded, failed, status])
