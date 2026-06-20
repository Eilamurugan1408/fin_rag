import sqlite3
import logging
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
    """Initializes the database schema if tables do not exist."""
    logger.info(f"Initializing database at {SQLITE_DB_PATH_ABS}")
    conn = get_db_connection()
    cursor = conn.cursor()
    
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
        accession_number TEXT NOT NULL,
        url TEXT NOT NULL,
        file_path TEXT NOT NULL,
        processed_at TEXT,
        status TEXT NOT NULL,
        FOREIGN KEY (ticker) REFERENCES companies(ticker) ON DELETE CASCADE
    );
    """)
    
    conn.commit()
    conn.close()
    logger.info("Database initialized successfully.")
