import logging
from contextlib import closing
from datetime import datetime, timezone
from hashlib import md5, sha256
from pathlib import Path
from typing import Optional
from finsight.config import RAW_CACHE_DIR
from finsight.database.connection import get_db_connection
from finsight.database import models
from finsight.database.keyword_index import replace_document_keywords
from finsight.ingestion.edgar_client import download_filings, get_cik_for_ticker, get_company_name_from_sec
from finsight.ingestion.parser import parse_document
from finsight.ingestion.chunker import chunk_text
from finsight.ingestion.embedder import get_embeddings
from finsight.ingestion.files import write_file_atomically
from finsight.vector_db.client import replace_document_chunks

logger = logging.getLogger(__name__)

def _index_document(conn, file_path: str, ticker: str, form_type: str, year: int, doc_id: str, **source_metadata):
    text = parse_document(file_path)
    chunks = chunk_text(text, ticker, form_type, year, doc_id)
    if not chunks:
        raise ValueError("Document has no indexable text.")

    metadata = {key: value for key, value in source_metadata.items() if value is not None}
    for chunk in chunks:
        chunk.update(metadata)
    embeddings = get_embeddings([chunk["text"] for chunk in chunks])
    replace_document_chunks(doc_id, chunks, embeddings)
    with conn:
        replace_document_keywords(conn, doc_id, chunks)
        models.update_document_status(conn, doc_id, "PROCESSED", datetime.now(timezone.utc).isoformat())


def ingest_ticker_filings(
    ticker: str, form_type: str, fiscal_year: int, fiscal_quarter: Optional[int] = None
) -> list[str]:
    """Index every matching SEC accession, updating any corresponding legacy document in place."""
    ticker = ticker.upper()
    form_type = form_type.upper()
    doc_ids = []
    failures = []

    with closing(get_db_connection()) as conn:
        company = models.get_company(conn, ticker)
        if company:
            cik = company["cik"]
        else:
            cik = get_cik_for_ticker(ticker)
            models.add_company(conn, ticker, get_company_name_from_sec(ticker), cik)
        # A transcript upload can register a placeholder when SEC is unavailable.
        if not cik.isdigit():
            cik = get_cik_for_ticker(ticker)
            models.add_company(conn, ticker, get_company_name_from_sec(ticker), cik)

        for filing in download_filings(cik, form_type, fiscal_year, fiscal_quarter):
            accession = filing["accession_number"]
            existing = models.get_filing_by_accession(conn, accession)
            doc_id = existing["id"] if existing else accession
            period = {
                "fiscal_year": filing["fiscal_year"],
                "fiscal_quarter": filing["fiscal_quarter"],
                "report_date": filing["report_date"],
            }
            try:
                models.add_document(
                    conn, doc_id, ticker, form_type, filing["filing_date"],
                    accession, filing["url"], filing["file_path"], **period,
                )
                _index_document(
                    conn, filing["file_path"], ticker, form_type, int(filing["filing_date"][:4]), doc_id,
                    accession_number=accession, filing_date=filing["filing_date"], **period,
                )
                doc_ids.append(doc_id)
            except Exception as exc:
                models.update_document_status(conn, doc_id, "FAILED")
                failures.append((accession, exc))
                logger.exception("Failed to index SEC filing %s", accession)

    if failures:
        failed_accessions = ", ".join(accession for accession, _ in failures)
        raise RuntimeError(f"Failed to index SEC filings: {failed_accessions}") from failures[0][1]
    if not doc_ids:
        quarter = f" Q{fiscal_quarter}" if fiscal_quarter is not None else ""
        raise FileNotFoundError(f"No {form_type} filings found for {ticker} FY{fiscal_year}{quarter}.")
    return doc_ids


def ingest_ticker_filing(ticker: str, form_type: str, year: int) -> str:
    """Compatibility entry point. Index all matching filings and return the first document ID."""
    return ingest_ticker_filings(ticker, form_type, year)[0]


def ingest_transcript_file(
    ticker: str,
    year: int,
    quarter: Optional[int],
    file_name: str,
    file_content: bytes
) -> str:
    """
    Orchestrates the ingestion pipeline for an earnings call transcript (PDF/TXT).
    1. Fetches CIK and company name if company is not already in SQLite DB.
    2. Saves the uploaded file content to data/raw_filings/TRANSCRIPTS.
    3. Registers it as PENDING in SQLite.
    4. Extracts text from the raw transcript.
    5. Chunks the text.
    6. Embeds chunks.
    7. Stores vectors and text in ChromaDB (with form_type="TRANSCRIPT").
    8. Marks document as PROCESSED in SQLite.
    Returns the document ID on success.
    """
    ticker = ticker.upper()
    quarter_str = f"Q{quarter}" if quarter else ""
    form_type = "TRANSCRIPT"
    
    conn = get_db_connection()
    doc_id = None
    
    try:
        # Step 1: Check if company exists in DB, otherwise fetch and add it
        company = models.get_company(conn, ticker)
        if not company:
            logger.info(f"Company {ticker} not found in DB. Fetching metadata from SEC EDGAR...")
            try:
                cik = get_cik_for_ticker(ticker)
                name = get_company_name_from_sec(ticker)
            except Exception as e:
                logger.warning(f"Failed to fetch metadata from SEC EDGAR for {ticker}: {e}. Using defaults.")
                cik = f"MOCK{md5(ticker.encode(), usedforsecurity=False).hexdigest()[:6]}"
                name = f"{ticker} Corp"
            models.add_company(conn, ticker, name, cik)
            logger.info(f"Registered company {ticker} ({name}, CIK: {cik}) in SQLite.")
            
        # Use a content-addressed path so a later upload with the same name cannot replace this file.
        cache_dir = RAW_CACHE_DIR / "TRANSCRIPTS"
        cache_dir.mkdir(parents=True, exist_ok=True)
        file_name = Path(file_name.replace("\\", "/")).name
        suffix = Path(file_name).suffix.lower()
        local_file_path = cache_dir / f"{sha256(file_content).hexdigest()}{suffix}"
        if not local_file_path.is_file():
            write_file_atomically(local_file_path, file_content)

        # Preserve the existing transcript identity when recovering or re-uploading a document.
        file_hash = md5(file_content, usedforsecurity=False).hexdigest()[:10]
        q_suffix = f"_{quarter_str}" if quarter_str else ""
        doc_id = f"{ticker}_{form_type}_{year}{q_suffix}_{file_hash}"
        accession_number = file_hash
        
        # Add to SQLite DB as PENDING
        existing = models.get_document(conn, doc_id)
        filing_date = existing["filing_date"] if existing else datetime.now(timezone.utc).date().isoformat()
        models.add_document(
            conn=conn,
            doc_id=doc_id,
            ticker=ticker,
            form_type=form_type,
            filing_date=filing_date,
            accession_number=accession_number,
            url=f"LOCAL://{file_name}",
            file_path=str(local_file_path),
            status="PENDING",
            fiscal_year=year,
            fiscal_quarter=quarter,
        )

        _index_document(
            conn, str(local_file_path), ticker, form_type, year, doc_id,
            fiscal_year=year, fiscal_quarter=quarter,
        )

        logger.info(f"Successfully processed and indexed {ticker} {form_type} for {year}. Doc ID: {doc_id}")
        return doc_id
        
    except Exception as e:
        logger.error(f"Failed to ingest transcript for {ticker} {year}: {e}")
        if doc_id:
            try:
                models.update_document_status(conn, doc_id, "FAILED")
            except Exception as db_err:
                logger.error(f"Failed to update document status to FAILED in SQLite: {db_err}")
        raise e
    finally:
        conn.close()

