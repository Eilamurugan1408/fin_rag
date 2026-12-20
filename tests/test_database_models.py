from contextlib import closing
import sqlite3

from finsight.database import connection, models


def test_add_and_get_company(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        models.add_company(conn, "aapl", "Apple Inc.", "0000320193")
        company = models.get_company(conn, "AAPL")
        assert company is not None
        assert company["ticker"] == "AAPL"  # normalized to uppercase
        assert company["name"] == "Apple Inc."
        assert company["cik"] == "0000320193"
    finally:
        conn.close()


def test_add_company_upserts_on_conflict(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        models.add_company(conn, "AAPL", "Old Name", "0000320193")
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")

        companies = models.list_companies(conn)
        assert len(companies) == 1
        assert companies[0]["name"] == "Apple Inc."
    finally:
        conn.close()


def test_get_company_missing_returns_none(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        assert models.get_company(conn, "NOPE") is None
    finally:
        conn.close()


def test_add_document_and_lifecycle(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")
        models.add_document(
            conn=conn,
            doc_id="AAPL_10-K_2024_ACC1",
            ticker="AAPL",
            form_type="10-K",
            filing_date="2024-11-01",
            accession_number="ACC1",
            url="https://example.com/doc",
            file_path="/tmp/doc.html",
            status="PENDING",
        )

        doc = models.get_document(conn, "AAPL_10-K_2024_ACC1")
        assert doc["status"] == "PENDING"
        assert doc["processed_at"] is None

        models.update_document_status(conn, "AAPL_10-K_2024_ACC1", "PROCESSED", processed_at="2024-11-01T00:00:00")
        doc = models.get_document(conn, "AAPL_10-K_2024_ACC1")
        assert doc["status"] == "PROCESSED"
        assert doc["processed_at"] == "2024-11-01T00:00:00"
    finally:
        conn.close()


def test_update_document_status_to_failed_without_timestamp(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")
        models.add_document(
            conn=conn, doc_id="D1", ticker="AAPL", form_type="10-K",
            filing_date="2024-01-01", accession_number="ACC1",
            url="u", file_path="p", status="PENDING",
        )
        models.update_document_status(conn, "D1", "FAILED")
        doc = models.get_document(conn, "D1")
        assert doc["status"] == "FAILED"
        assert doc["processed_at"] is None
    finally:
        conn.close()


def test_list_documents_filters_by_ticker(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        models.add_company(conn, "AAPL", "Apple Inc.", "CIK1")
        models.add_company(conn, "TSLA", "Tesla Inc.", "CIK2")
        models.add_document(
            conn=conn, doc_id="D1", ticker="AAPL", form_type="10-K",
            filing_date="2024-01-01", accession_number="A1", url="u", file_path="p",
        )
        models.add_document(
            conn=conn, doc_id="D2", ticker="TSLA", form_type="10-K",
            filing_date="2024-02-01", accession_number="A2", url="u", file_path="p",
        )

        aapl_docs = models.list_documents(conn, ticker="AAPL")
        assert [d["id"] for d in aapl_docs] == ["D1"]

        all_docs = models.list_documents(conn)
        assert {d["id"] for d in all_docs} == {"D1", "D2"}
    finally:
        conn.close()


def test_get_document_missing_returns_none(temp_sqlite_db):
    conn = connection.get_db_connection()
    try:
        assert models.get_document(conn, "NOPE") is None
    finally:
        conn.close()


def test_migrates_existing_filing_catalog_without_guessing_fiscal_year(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy.db"
    monkeypatch.setattr(connection, "SQLITE_DB_PATH_ABS", db_path)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript("""
            CREATE TABLE companies (ticker TEXT PRIMARY KEY, name TEXT, cik TEXT);
            CREATE TABLE documents (
                id TEXT PRIMARY KEY, ticker TEXT, form_type TEXT, filing_date TEXT,
                accession_number TEXT, url TEXT, file_path TEXT, processed_at TEXT, status TEXT
            );
            INSERT INTO companies VALUES ('AAPL', 'Apple Inc.', '0000320193');
            INSERT INTO documents VALUES (
                'legacy-id', 'AAPL', '10-K', '2025-01-30', '0000320193-25-000001',
                'https://example.com', 'old.htm', NULL, 'PROCESSED'
            );
        """)

    connection.init_db()
    connection.init_db()
    with closing(connection.get_db_connection()) as conn:
        existing = models.get_filing_by_accession(conn, "0000320193-25-000001")
        assert existing["id"] == "legacy-id"
        assert existing["fiscal_year"] is None
        assert models.list_documents(conn, fiscal_year=2025) == []
        models.add_document(
            conn, existing["id"], "AAPL", "10-K", existing["filing_date"],
            existing["accession_number"], existing["url"], "new.htm",
            report_date="2024-12-31", fiscal_year=2024,
        )
        filings = models.list_documents(conn, fiscal_year=2024)
        assert [(filing["id"], filing["report_date"]) for filing in filings] == [("legacy-id", "2024-12-31")]
