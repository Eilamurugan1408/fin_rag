import sqlite3
from typing import List, Dict, Optional, Any

def add_company(conn: sqlite3.Connection, ticker: str, name: str, cik: str):
    """Inserts a company or updates if already exists."""
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO companies (ticker, name, cik)
        VALUES (?, ?, ?)
        ON CONFLICT(ticker) DO UPDATE SET
            name=excluded.name,
            cik=excluded.cik;
        """,
        (ticker.upper(), name, cik)
    )
    conn.commit()

def get_company(conn: sqlite3.Connection, ticker: str) -> Optional[Dict[str, Any]]:
    """Retrieves a single company by ticker."""
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM companies WHERE ticker = ?;", (ticker.upper(),))
    row = cursor.fetchone()
    return dict(row) if row else None

def list_companies(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Retrieves all companies."""
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM companies;")
    return [dict(row) for row in cursor.fetchall()]

def add_document(
    conn: sqlite3.Connection,
    doc_id: str,
    ticker: str,
    form_type: str,
    filing_date: str,
    accession_number: str,
    url: str,
    file_path: str,
    status: str = "PENDING"
):
    """Inserts a document."""
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO documents (id, ticker, form_type, filing_date, accession_number, url, file_path, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            status=excluded.status,
            file_path=excluded.file_path;
        """,
        (doc_id, ticker.upper(), form_type, filing_date, accession_number, url, file_path, status)
    )
    conn.commit()

def update_document_status(
    conn: sqlite3.Connection,
    doc_id: str,
    status: str,
    processed_at: Optional[str] = None
):
    """Updates the status and processed timestamp of a document."""
    cursor = conn.cursor()
    if processed_at:
        cursor.execute(
            "UPDATE documents SET status = ?, processed_at = ? WHERE id = ?;",
            (status, processed_at, doc_id)
        )
    else:
        cursor.execute(
            "UPDATE documents SET status = ? WHERE id = ?;",
            (status, doc_id)
        )
    conn.commit()

def list_documents(conn: sqlite3.Connection, ticker: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieves documents, optionally filtering by ticker."""
    cursor = conn.cursor()
    if ticker:
        cursor.execute("SELECT * FROM documents WHERE ticker = ? ORDER BY filing_date DESC;", (ticker.upper(),))
    else:
        cursor.execute("SELECT * FROM documents ORDER BY filing_date DESC;")
    return [dict(row) for row in cursor.fetchall()]

def get_document(conn: sqlite3.Connection, doc_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves a single document by ID."""
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM documents WHERE id = ?;", (doc_id,))
    row = cursor.fetchone()
    return dict(row) if row else None
