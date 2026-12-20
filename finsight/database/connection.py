import sqlite3
import logging
from contextlib import closing
from finsight.config import SQLITE_DB_PATH_ABS

logger = logging.getLogger(__name__)

def get_db_connection():
    """Get a raw SQLite connection with row factory enabled."""
    conn = sqlite3.connect(str(SQLITE_DB_PATH_ABS))
    conn.row_factory = sqlite3.Row
    # Enable foreign keys
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn

def init_db():
    """Create or migrate the catalog in one SQLite transaction."""
    from finsight.database.keyword_index import create_schema as create_keyword_schema

    logger.info(f"Initializing database at {SQLITE_DB_PATH_ABS}")
    with closing(get_db_connection()) as conn, conn:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
    
        # Create companies table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS companies (
            ticker TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            cik TEXT UNIQUE NOT NULL
        );
        """)
    
        # Create documents table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            ticker TEXT NOT NULL,
            form_type TEXT NOT NULL,
            filing_date TEXT NOT NULL,
            report_date TEXT,
            fiscal_year INTEGER,
            fiscal_quarter INTEGER,
            accession_number TEXT NOT NULL,
            url TEXT NOT NULL,
            file_path TEXT NOT NULL,
            processed_at TEXT,
            status TEXT NOT NULL,
            FOREIGN KEY (ticker) REFERENCES companies(ticker) ON DELETE CASCADE
        );
        """)

        existing_columns = {column["name"] for column in cursor.execute("PRAGMA table_info(documents)")}
        for name, column_type in (("report_date", "TEXT"), ("fiscal_year", "INTEGER"), ("fiscal_quarter", "INTEGER")):
            if name not in existing_columns:
                cursor.execute(f"ALTER TABLE documents ADD COLUMN {name} {column_type}")
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS documents_accession ON documents(accession_number)
            WHERE form_type IN ('10-K', '10-Q')
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS ingestion_jobs (
                id TEXT PRIMARY KEY,
                input_key TEXT NOT NULL,
                ticker TEXT NOT NULL,
                form_type TEXT NOT NULL,
                fiscal_year INTEGER NOT NULL,
                fiscal_quarter INTEGER,
                file_name TEXT,
                file_content BLOB,
                status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
                attempts INTEGER NOT NULL DEFAULT 0,
                failures INTEGER NOT NULL DEFAULT 0,
                available_at REAL NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                last_error TEXT,
                document_ids TEXT NOT NULL DEFAULT '[]'
            )
        """)
        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS ingestion_jobs_active_input ON ingestion_jobs(input_key)
            WHERE status IN ('queued', 'running')
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS ingestion_jobs_schedule ON ingestion_jobs(status, available_at)
        """)
        create_keyword_schema(conn)
    logger.info("Database initialized successfully.")
