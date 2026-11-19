import threading
from scraper.core.db import connect as connect_db
import duckdb


class Database:
    """DuckDB database manager for tracking novels and chapters"""

    SCHEMA = """
    CREATE TABLE IF NOT EXISTS novels (
        id INTEGER PRIMARY KEY,
        name VARCHAR NOT NULL,
        slug VARCHAR NOT NULL,
        url VARCHAR NOT NULL,
        site VARCHAR NOT NULL,
        status VARCHAR DEFAULT 'ongoing',
        total_chapters INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_checked_at TIMESTAMP,
        completed_at TIMESTAMP,
        UNIQUE(slug, site)
    );

    CREATE TABLE IF NOT EXISTS chapters (
        id INTEGER PRIMARY KEY,
        novel_id INTEGER REFERENCES novels(id),
        chapter_num INTEGER NOT NULL,
        title VARCHAR,
        file_path VARCHAR,
        char_count INTEGER,
        downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        in_obsidian BOOLEAN DEFAULT FALSE,
        moved_at TIMESTAMP,
        UNIQUE(novel_id, chapter_num)
    );

    CREATE TABLE IF NOT EXISTS sync_logs (
        id INTEGER PRIMARY KEY,
        novel_id INTEGER REFERENCES novels(id),
        checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        latest_available INTEGER,
        new_chapters_found INTEGER,
        chapters_downloaded INTEGER,
        novel_completed BOOLEAN DEFAULT FALSE,
        status VARCHAR
    );

    CREATE SEQUENCE IF NOT EXISTS novels_id_seq;
    CREATE SEQUENCE IF NOT EXISTS chapters_id_seq;
    CREATE SEQUENCE IF NOT EXISTS sync_logs_id_seq;
    """

    def __init__(self, db_path):
        self.db_path = db_path
        self.conn = None

    _lock = threading.RLock()

    def connect(self):
        """Connect to database (reentrant; schema initialized once per process)"""
        self._lock.acquire()
        self._depth = getattr(self, '_depth', 0) + 1
        if self._depth > 1:
            return self
        self.conn = connect_db(self.db_path)
        if getattr(self, '_schema_ready', False):
            return self
        self._schema_ready = True
        for statement in self.SCHEMA.split(';'):
            statement = statement.strip()
            if statement:
                try:
                    self.conn.execute(statement)
                except Exception:
                    pass  # Ignore errors for existing objects
        return self

    def close(self):
        """Close database connection"""
        try:
            self._depth = getattr(self, '_depth', 1) - 1
            if self._depth == 0 and self.conn:
                self.conn.close()
                self.conn = None
        finally:
            self._lock.release()

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    # Novel operations
    def add_novel(self, name, slug, url, site, status='ongoing'):
        """Add a new novel to track"""
        try:
            self.conn.execute("""
                INSERT INTO novels (id, name, slug, url, site, status)
                VALUES (nextval('novels_id_seq'), ?, ?, ?, ?, ?)
            """, [name, slug, url, site, status])
            return self.conn.execute(
                "SELECT id FROM novels WHERE slug = ? AND site = ?", [slug, site]
            ).fetchone()[0]
        except duckdb.ConstraintException:
            # Already exists, return existing ID
            result = self.conn.execute(
                "SELECT id FROM novels WHERE slug = ? AND site = ?", [slug, site]
            ).fetchone()
            return result[0] if result else None

    def get_novel(self, novel_id=None, name=None, slug=None, site=None):
        """Get a novel by ID, name, or slug+site"""
        if novel_id:
            result = self.conn.execute(
                "SELECT * FROM novels WHERE id = ?", [novel_id]
            ).fetchone()
        elif name:
            result = self.conn.execute(
                "SELECT * FROM novels WHERE name = ?", [name]
            ).fetchone()
        elif slug and site:
            result = self.conn.execute(
                "SELECT * FROM novels WHERE slug = ? AND site = ?", [slug, site]
            ).fetchone()
        else:
            return None

        if result:
            columns = ['id', 'name', 'slug', 'url', 'site', 'status',
                       'total_chapters', 'created_at', 'last_checked_at', 'completed_at']
            return dict(zip(columns, result))
        return None

    def list_novels(self):
        """List all tracked novels with chapter counts"""
        results = self.conn.execute("""
            SELECT
                n.id, n.name, n.slug, n.site, n.status, n.url,
                COALESCE(MAX(c.chapter_num), 0) as latest_chapter,
                COUNT(c.id) as chapter_count
            FROM novels n
            LEFT JOIN chapters c ON n.id = c.novel_id
            GROUP BY n.id, n.name, n.slug, n.site, n.status, n.url
            ORDER BY n.name
        """).fetchall()

        novels = []
        for row in results:
            novels.append({
                'id': row[0],
                'name': row[1],
                'slug': row[2],
                'site': row[3],
                'status': row[4],
                'url': row[5],
                'latest_chapter': row[6],
                'chapter_count': row[7],
            })
        return novels

    def update_novel(self, novel_id, **kwargs):
        """Update novel fields"""
        valid_fields = ['name', 'status', 'total_chapters', 'last_checked_at', 'completed_at']
        updates = []
        values = []
        for field, value in kwargs.items():
            if field in valid_fields:
                updates.append(f"{field} = ?")
                values.append(value)

        if updates:
            values.append(novel_id)
            self.conn.execute(
                f"UPDATE novels SET {', '.join(updates)} WHERE id = ?",
                values
            )

    def set_novel_source(self, novel_id, url, slug, site):
        """Point a novel at a new site, keeping its chapters and sync history.

        slug/site sit in a UNIQUE index, so DuckDB treats the UPDATE as delete+insert
        and rejects it while chapters/sync_logs reference the row -- even inside a
        transaction that deleted them. So: copy child rows to real (crash-safe)
        tables, commit the delete, update, restore.
        """
        tables = ('chapters', 'sync_logs')
        for t in tables:
            self.conn.execute(f"CREATE OR REPLACE TABLE parked_{t} AS SELECT * FROM {t} WHERE novel_id = ?", [novel_id])
        for t in tables:
            self.conn.execute(f"DELETE FROM {t} WHERE novel_id = ?", [novel_id])
        try:
            self.conn.execute("UPDATE novels SET url = ?, slug = ?, site = ? WHERE id = ?",
                              [url, slug, site, novel_id])
        finally:
            for t in tables:
                self.conn.execute(f"INSERT INTO {t} SELECT * FROM parked_{t}")
                self.conn.execute(f"DROP TABLE parked_{t}")

    def remove_novel(self, novel_id):
        """Remove a novel and its chapters"""
        self.conn.execute("DELETE FROM chapters WHERE novel_id = ?", [novel_id])
        self.conn.execute("DELETE FROM sync_logs WHERE novel_id = ?", [novel_id])
        self.conn.execute("DELETE FROM novels WHERE id = ?", [novel_id])

    # Chapter operations
    def add_chapter(self, novel_id, chapter_num, title=None, file_path=None, char_count=None):
        """Add a chapter record"""
        try:
            self.conn.execute("""
                INSERT INTO chapters (id, novel_id, chapter_num, title, file_path, char_count)
                VALUES (nextval('chapters_id_seq'), ?, ?, ?, ?, ?)
            """, [novel_id, chapter_num, title, file_path, char_count])
            return True
        except duckdb.ConstraintException:
            # Already exists, update instead
            self.conn.execute("""
                UPDATE chapters
                SET title = COALESCE(?, title),
                    file_path = COALESCE(?, file_path),
                    char_count = COALESCE(?, char_count)
                WHERE novel_id = ? AND chapter_num = ?
            """, [title, file_path, char_count, novel_id, chapter_num])
            return False

    def get_latest_chapter(self, novel_id):
        """Get the latest downloaded chapter number"""
        result = self.conn.execute(
            "SELECT MAX(chapter_num) FROM chapters WHERE novel_id = ?", [novel_id]
        ).fetchone()
        return result[0] if result and result[0] else 0

    def get_chapters(self, novel_id, in_obsidian=None):
        """Get chapters for a novel"""
        query = "SELECT chapter_num, title, file_path, in_obsidian FROM chapters WHERE novel_id = ?"
        params = [novel_id]

        if in_obsidian is not None:
            query += " AND in_obsidian = ?"
            params.append(in_obsidian)

        query += " ORDER BY chapter_num"

        results = self.conn.execute(query, params).fetchall()
        return [{'chapter_num': r[0], 'title': r[1], 'file_path': r[2], 'in_obsidian': r[3]}
                for r in results]

    def mark_chapters_moved(self, novel_id, chapter_nums):
        """Mark chapters as moved to Obsidian"""
        if not chapter_nums:
            return
        placeholders = ','.join(['?'] * len(chapter_nums))
        self.conn.execute(f"""
            UPDATE chapters
            SET in_obsidian = TRUE, moved_at = CURRENT_TIMESTAMP
            WHERE novel_id = ? AND chapter_num IN ({placeholders})
        """, [novel_id] + list(chapter_nums))

    # Sync log operations
    def add_sync_log(self, novel_id, latest_available, new_found, downloaded, status, completed=False):
        """Add a sync log entry"""
        self.conn.execute("""
            INSERT INTO sync_logs (id, novel_id, latest_available, new_chapters_found,
                                   chapters_downloaded, status, novel_completed)
            VALUES (nextval('sync_logs_id_seq'), ?, ?, ?, ?, ?, ?)
        """, [novel_id, latest_available, new_found, downloaded, status, completed])
