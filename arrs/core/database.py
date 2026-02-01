"""Database management for ARRS.

Handles SQLite database initialization, schema creation, and connection management.
FTS5 virtual tables for full-text search.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

SCHEMA_VERSION = 1

SCHEMA_SQL = """
-- Cases
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    docket TEXT,
    agency_name TEXT,
    agency_type TEXT DEFAULT 'federal',
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Documents
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    doc_id TEXT NOT NULL UNIQUE,
    title TEXT,
    filename TEXT,
    file_path TEXT,
    file_type TEXT,
    file_size INTEGER,
    page_count INTEGER,
    text_content TEXT,
    ocr_applied BOOLEAN DEFAULT 0,
    status TEXT DEFAULT 'pending',
    source TEXT,
    author TEXT,
    date_created TEXT,
    date_received TEXT,
    bates_begin TEXT,
    bates_end TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE CASCADE
);

-- Document codes (Relativity-style coding)
CREATE TABLE IF NOT EXISTS document_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    code_type TEXT NOT NULL,
    code_value TEXT NOT NULL,
    coded_by TEXT DEFAULT 'system',
    coded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    notes TEXT,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
    UNIQUE(document_id, code_type, code_value)
);

-- Custom tags
CREATE TABLE IF NOT EXISTS document_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    tag TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
    UNIQUE(document_id, tag)
);

-- Entities (people, organizations, locations)
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    aliases TEXT,
    metadata TEXT,
    FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE CASCADE
);

-- Entity mentions in documents
CREATE TABLE IF NOT EXISTS entity_mentions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL,
    document_id INTEGER NOT NULL,
    mention_text TEXT,
    context TEXT,
    page_number INTEGER,
    position INTEGER,
    FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

-- Analysis results
CREATE TABLE IF NOT EXISTS analysis_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    analysis_type TEXT NOT NULL,
    theory_id TEXT,
    score REAL,
    confidence TEXT,
    evidence TEXT,
    details TEXT,
    analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
);

-- Contradictions
CREATE TABLE IF NOT EXISTS contradictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    entity_id INTEGER,
    doc_id_a INTEGER NOT NULL,
    doc_id_b INTEGER NOT NULL,
    statement_a TEXT NOT NULL,
    statement_b TEXT NOT NULL,
    contradiction_type TEXT,
    severity TEXT DEFAULT 'moderate',
    explanation TEXT,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE CASCADE,
    FOREIGN KEY (doc_id_a) REFERENCES documents(id),
    FOREIGN KEY (doc_id_b) REFERENCES documents(id)
);

-- Timeline events
CREATE TABLE IF NOT EXISTS timeline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER NOT NULL,
    document_id INTEGER,
    event_date TEXT NOT NULL,
    event_type TEXT,
    description TEXT NOT NULL,
    actors TEXT,
    significance TEXT DEFAULT 'normal',
    anomaly_flag BOOLEAN DEFAULT 0,
    anomaly_reason TEXT,
    FOREIGN KEY (case_id) REFERENCES cases(id) ON DELETE CASCADE,
    FOREIGN KEY (document_id) REFERENCES documents(id)
);

-- FTS5 full-text search index
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    doc_id,
    title,
    text_content,
    content='documents',
    content_rowid='id',
    tokenize='porter unicode61'
);

-- Triggers to keep FTS in sync
CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, doc_id, title, text_content)
    VALUES (new.id, new.doc_id, new.title, new.text_content);
END;

CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, doc_id, title, text_content)
    VALUES ('delete', old.id, old.doc_id, old.title, old.text_content);
END;

CREATE TRIGGER IF NOT EXISTS documents_au AFTER UPDATE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, doc_id, title, text_content)
    VALUES ('delete', old.id, old.doc_id, old.title, old.text_content);
    INSERT INTO documents_fts(rowid, doc_id, title, text_content)
    VALUES (new.id, new.doc_id, new.title, new.text_content);
END;

-- Schema version tracking
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


class Database:
    """Manages SQLite database connections and schema."""

    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            db_path = "arrs.db"
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self):
        with self.connection() as conn:
            conn.executescript(SCHEMA_SQL)
            existing = conn.execute(
                "SELECT version FROM schema_version ORDER BY version DESC LIMIT 1"
            ).fetchone()
            if existing is None:
                conn.execute(
                    "INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,)
                )

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def execute(self, sql: str, params: tuple = ()):
        with self.connection() as conn:
            cursor = conn.execute(sql, params)
            return cursor

    def fetchone(self, sql: str, params: tuple = ()):
        with self.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: tuple = ()):
        with self.connection() as conn:
            return conn.execute(sql, params).fetchall()
