import json
import logging
import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from typing import Any

from finsight.database.connection import get_db_connection

logger = logging.getLogger(__name__)


def create_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS keyword_chunks (
            rowid INTEGER PRIMARY KEY,
            chunk_id TEXT NOT NULL UNIQUE,
            doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            text TEXT NOT NULL,
            ticker TEXT NOT NULL,
            form_type TEXT NOT NULL,
            year INTEGER NOT NULL,
            fiscal_year INTEGER,
            fiscal_quarter INTEGER,
            metadata TEXT NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS keyword_chunks_document ON keyword_chunks(doc_id)")
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS keyword_fts
        USING fts5(text, content='keyword_chunks', content_rowid='rowid')
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS keyword_chunks_insert AFTER INSERT ON keyword_chunks BEGIN
            INSERT INTO keyword_fts(rowid, text) VALUES (new.rowid, new.text);
        END
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS keyword_chunks_delete AFTER DELETE ON keyword_chunks BEGIN
            INSERT INTO keyword_fts(keyword_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
        END
    """)
    conn.execute("CREATE TABLE IF NOT EXISTS keyword_index_migrations (version INTEGER PRIMARY KEY)")


def _insert_chunks(
    conn: sqlite3.Connection, chunks: Iterable[tuple[str, str, dict[str, Any]]]
) -> None:
    conn.executemany(
        """
        INSERT INTO keyword_chunks (
            chunk_id, text, doc_id, ticker, form_type, year, fiscal_year, fiscal_quarter, metadata
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            (
                chunk_id, text, meta["doc_id"], meta["ticker"], meta["form_type"], meta["year"],
                meta.get("fiscal_year"), meta.get("fiscal_quarter"), json.dumps(meta),
            )
            for chunk_id, text, meta in chunks
        ),
    )


def replace_document_keywords(conn: sqlite3.Connection, doc_id: str, chunks: list[dict[str, Any]]) -> None:
    """Replace the document's postings inside the caller's publication transaction."""
    conn.execute("DELETE FROM keyword_chunks WHERE doc_id = ?", (doc_id,))
    _insert_chunks(conn, (
        (chunk["id"], chunk["text"], {key: value for key, value in chunk.items() if key not in ("id", "text")})
        for chunk in chunks
    ))


def backfill_keyword_index() -> None:
    """Copy published passages from an existing Chroma index without embedding them again."""
    from finsight.vector_db.client import iter_document_chunks

    with closing(get_db_connection()) as conn:
        if conn.execute("SELECT 1 FROM keyword_index_migrations WHERE version = 1").fetchone():
            return

        last_id = ""
        while True:
            # Ingestion commits PENDING before modifying Chroma. A write transaction keeps
            # this batch's published documents stable until their keyword entries commit.
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM keyword_index_migrations WHERE version = 1").fetchone():
                    return
                documents = conn.execute("""
                    SELECT d.id FROM documents AS d
                    WHERE d.id > ? AND d.status = 'PROCESSED'
                      AND NOT EXISTS (SELECT 1 FROM keyword_chunks AS c WHERE c.doc_id = d.id)
                    ORDER BY d.id
                    LIMIT 100
                """, (last_id,)).fetchall()
                if not documents:
                    conn.execute("INSERT INTO keyword_index_migrations(version) VALUES (1)")
                    logger.info("SQLite keyword index backfill completed.")
                    return
                doc_ids = [row["id"] for row in documents]
                chunks = iter_document_chunks(doc_ids)
                _insert_chunks(conn, ((chunk["id"], chunk["text"], chunk["metadata"]) for chunk in chunks))
                last_id = doc_ids[-1]


def get_published_keyword_chunk(chunk_id: str) -> dict[str, Any] | None:
    with closing(get_db_connection()) as conn:
        row = conn.execute(
            """
            SELECT c.text, c.metadata FROM keyword_chunks AS c
            JOIN documents AS d ON d.id = c.doc_id
            WHERE c.chunk_id = ? AND d.status = 'PROCESSED'
            """,
            (chunk_id,),
        ).fetchone()
    if row is None:
        return None
    return {"text": row["text"], "metadata": json.loads(row["metadata"])}


def search_keywords(
    query: str,
    n_results: int = 8,
    ticker: str | None = None,
    form_type: str | None = None,
    year: int | None = None,
    fiscal_year: int | None = None,
    fiscal_quarter: int | None = None,
    excluded_document_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    # Treat punctuation and FTS operators in user input as ordinary query text.
    terms = dict.fromkeys(re.findall(r"[^\W_]+", query.lower()))
    if not terms or n_results < 1:
        return []
    match = " OR ".join(f'"{term}"' for term in terms)
    conditions = ["keyword_fts MATCH ?", "d.status = 'PROCESSED'"]
    parameters = [match]
    for column, value in (
        ("ticker", ticker.upper() if ticker else None),
        ("form_type", form_type.upper() if form_type else None),
        ("year", year),
        ("fiscal_year", fiscal_year),
        ("fiscal_quarter", fiscal_quarter),
    ):
        if value is not None:
            conditions.append(f"c.{column} = ?")
            parameters.append(value)
    if excluded_document_ids:
        conditions.append(f"c.doc_id NOT IN ({', '.join('?' for _ in excluded_document_ids)})")
        parameters.extend(excluded_document_ids)

    with closing(get_db_connection()) as conn:
        rows = conn.execute(
            f"""
            SELECT c.chunk_id, c.text, c.metadata, keyword_fts.rank
            FROM keyword_fts
            JOIN keyword_chunks AS c ON c.rowid = keyword_fts.rowid
            JOIN documents AS d ON d.id = c.doc_id
            WHERE {' AND '.join(conditions)}
            ORDER BY keyword_fts.rank
            LIMIT ?
            """,
            (*parameters, n_results),
        )
        return [
            {
                "id": row["chunk_id"], "text": row["text"], "metadata": json.loads(row["metadata"]),
                # FTS5 uses lower rank for a better BM25 match. The fusion code uses higher scores.
                "bm25_score": -row["rank"],
            }
            for row in rows
        ]
