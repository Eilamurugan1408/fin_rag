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
    status: str = "PENDING",
    *,
    report_date: Optional[str] = None,
    fiscal_year: Optional[int] = None,
    fiscal_quarter: Optional[int] = None,
):
    """Inserts a document."""
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO documents (
            id, ticker, form_type, filing_date, accession_number, url, file_path, status,
            report_date, fiscal_year, fiscal_quarter
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            status=excluded.status,
            filing_date=excluded.filing_date,
            url=excluded.url,
            report_date=COALESCE(excluded.report_date, documents.report_date),
            fiscal_year=COALESCE(excluded.fiscal_year, documents.fiscal_year),
            fiscal_quarter=COALESCE(excluded.fiscal_quarter, documents.fiscal_quarter),
            file_path=excluded.file_path;
        """,
        (
            doc_id, ticker.upper(), form_type, filing_date, accession_number, url, file_path, status,
            report_date, fiscal_year, fiscal_quarter,
        )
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

def list_documents(
    conn: sqlite3.Connection, ticker: Optional[str] = None,
    fiscal_year: Optional[int] = None, fiscal_quarter: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Retrieves documents by ticker and reported fiscal period."""
    filters = []
    values = []
    if ticker:
        filters.append("ticker = ?")
        values.append(ticker.upper())
    if fiscal_year is not None:
        filters.append("fiscal_year = ?")
        values.append(fiscal_year)
    if fiscal_quarter is not None:
        filters.append("fiscal_quarter = ?")
        values.append(fiscal_quarter)
    where = " WHERE " + " AND ".join(filters) if filters else ""
    cursor = conn.execute(f"SELECT * FROM documents{where} ORDER BY filing_date DESC", values)
    return [dict(row) for row in cursor.fetchall()]


def get_filing_by_accession(conn: sqlite3.Connection, accession: str) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        "SELECT * FROM documents WHERE accession_number = ? AND form_type IN ('10-K', '10-Q') "
        "ORDER BY (id = accession_number) DESC, id LIMIT 1",
        (accession,),
    ).fetchone()
    return dict(row) if row else None


def get_document(conn: sqlite3.Connection, doc_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves a single document by ID."""
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM documents WHERE id = ?;", (doc_id,))
    row = cursor.fetchone()
    return dict(row) if row else None


def incomplete_document_ids(conn: sqlite3.Connection) -> list[str]:
    return [row["id"] for row in conn.execute("SELECT id FROM documents WHERE status IN ('PENDING', 'FAILED')")]
