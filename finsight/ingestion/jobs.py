import asyncio
import json
import logging
import sqlite3
from contextlib import closing
from hashlib import sha256
from os.path import normcase
from pathlib import Path
from time import time
from uuid import uuid4

from finsight.database import connection
from finsight.ingestion import pipeline

logger = logging.getLogger(__name__)

IDLE_SECONDS = 0.25
MAX_FAILURES = 3
PUBLIC_FIELDS = """
    id, ticker, form_type, fiscal_year, fiscal_quarter, status, attempts,
    created_at, updated_at, last_error, document_ids
"""


def _public_job(row):
    if row is None:
        return None
    job = dict(row)
    job["document_ids"] = json.loads(job["document_ids"])
    return job


def get_job(job_id: str):
    with closing(connection.get_db_connection()) as conn:
        return _public_job(conn.execute(
            f"SELECT {PUBLIC_FIELDS} FROM ingestion_jobs WHERE id = ?", (job_id,)
        ).fetchone())


def list_jobs(limit: int):
    with closing(connection.get_db_connection()) as conn:
        return [
            _public_job(row)
            for row in conn.execute(
                f"SELECT {PUBLIC_FIELDS} FROM ingestion_jobs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
            )
        ]


def _active_job_id(conn, input_key: str):
    row = conn.execute(
        "SELECT id FROM ingestion_jobs WHERE input_key = ? AND status IN ('queued', 'running')",
        (input_key,),
    ).fetchone()
    return row["id"] if row else None


def submit_job(
    ticker: str,
    form_type: str,
    fiscal_year: int,
    fiscal_quarter: int | None = None,
    *,
    file_name: str | None = None,
    file_content: bytes | None = None,
) -> str:
    ticker = ticker.strip().upper()
    form_type = form_type.upper()
    upload = None
    if file_content is not None:
        upload = (Path(file_name or "").suffix.lower(), sha256(file_content).hexdigest())
    input_key = json.dumps([ticker, form_type, fiscal_year, fiscal_quarter, upload])
    with closing(connection.get_db_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        active_id = _active_job_id(conn, input_key)
        if active_id:
            return active_id

        job_id = uuid4().hex
        now = time()
        conn.execute(
            """
            INSERT INTO ingestion_jobs (
                id, input_key, ticker, form_type, fiscal_year, fiscal_quarter,
                file_name, file_content, status, available_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)
            """,
            (job_id, input_key, ticker, form_type, fiscal_year, fiscal_quarter,
             file_name, file_content, now, now, now),
        )
        return job_id


def retry_job(job_id: str) -> str | None:
    with closing(connection.get_db_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        job = conn.execute("SELECT input_key, status FROM ingestion_jobs WHERE id = ?", (job_id,)).fetchone()
        if job is None:
            return None
        if job["status"] != "failed":
            return job_id
        active_id = _active_job_id(conn, job["input_key"])
        if active_id:
            return active_id

        now = time()
        conn.execute(
            """
            UPDATE ingestion_jobs SET status = 'queued', failures = 0, last_error = NULL,
                available_at = ?, updated_at = ? WHERE id = ?
            """,
            (now, now, job_id),
        )
        return job_id


def _claim_job():
    # The caller already holds the separate worker lock. Any running job was interrupted.
    with closing(connection.get_db_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        now = time()
        job = conn.execute(
            """
            SELECT * FROM ingestion_jobs
            WHERE status = 'running' OR (status = 'queued' AND available_at <= ?)
            ORDER BY (status = 'running') DESC, created_at, rowid LIMIT 1
            """,
            (now,),
        ).fetchone()
        if job is not None:
            conn.execute(
                "UPDATE ingestion_jobs SET status = 'running', attempts = attempts + 1, updated_at = ? WHERE id = ?",
                (now, job["id"]),
            )
        return job


def _import(job) -> list[str]:
    if job["form_type"] == "TRANSCRIPT":
        return [pipeline.ingest_transcript_file(
            ticker=job["ticker"],
            year=job["fiscal_year"],
            quarter=job["fiscal_quarter"],
            file_name=job["file_name"],
            file_content=job["file_content"],
        )]
    return pipeline.ingest_ticker_filings(job["ticker"], job["form_type"], job["fiscal_year"], job["fiscal_quarter"])


def _run_job(job) -> None:
    try:
        document_ids = _import(job)
    except Exception as exc:
        logger.exception("Ingestion job %s failed", job["id"])
        failures = job["failures"] + 1
        status = "failed" if failures >= MAX_FAILURES else "queued"
        now = time()
        delay = 2 ** (failures - 1)
        error = str(exc)
        if exc.__cause__:
            error = f"{error} ({exc.__cause__})"
        with closing(connection.get_db_connection()) as conn, conn:
            conn.execute(
                """
                UPDATE ingestion_jobs SET status = ?, failures = ?, last_error = ?,
                    available_at = ?, updated_at = ? WHERE id = ?
                """,
                (status, failures, error[:1000] or type(exc).__name__, now + delay, now, job["id"]),
            )
    else:
        with closing(connection.get_db_connection()) as conn, conn:
            conn.execute(
                """
                UPDATE ingestion_jobs SET status = 'succeeded', document_ids = ?, updated_at = ?,
                    last_error = NULL, file_content = NULL WHERE id = ?
                """,
                (json.dumps(document_ids), time(), job["id"]),
            )


def process_next_job() -> bool:
    """Process one attempt under an OS-backed lock that SQLite releases on process exit."""
    # Keep the worker transaction separate so API and catalog writes can proceed during ingestion.
    catalog_path = connection.SQLITE_DB_PATH_ABS
    catalog_key = sha256(normcase(catalog_path.name).encode()).hexdigest()[:10]
    lock_path = catalog_path.with_name(f".i-{catalog_key}")
    with closing(sqlite3.connect(lock_path, timeout=0)) as worker_lock:
        try:
            worker_lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                return False
            raise
        job = _claim_job()
        if job is None:
            return False
        _run_job(job)
        return True


async def serve_jobs(stopping: asyncio.Event) -> None:
    while not stopping.is_set():
        try:
            if await asyncio.to_thread(process_next_job):
                continue
        except Exception:
            logger.exception("Ingestion worker could not process the queue")
        try:
            await asyncio.wait_for(stopping.wait(), timeout=IDLE_SECONDS)
        except asyncio.TimeoutError:
            pass
