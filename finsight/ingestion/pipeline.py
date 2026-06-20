import logging
from datetime import datetime
from typing import Optional
from finsight.database.connection import get_db_connection
from finsight.database import models
from finsight.ingestion.edgar_client import download_filing, get_cik_for_ticker, get_company_name_from_sec
from finsight.ingestion.parser import parse_document
from finsight.ingestion.chunker import chunk_text
from finsight.ingestion.embedder import get_embeddings
from finsight.vector_db.client import upsert_chunks

logger = logging.getLogger(__name__)

def ingest_ticker_filing(ticker: str, form_type: str, year: int) -> str:
    """
    Orchestrates the entire ingestion pipeline for a given ticker, form type, and year.
    1. Fetches CIK and company name if company is not already in SQLite DB.
    2. Downloads raw filing and registers it as PENDING in SQLite.
    3. Extracts text from the raw filing.
    4. Chunks the text.
    5. Embeds chunks.
    6. Stores vectors and text in ChromaDB.
    7. Marks document as PROCESSED in SQLite.
    Returns the document ID on success.
    """
    ticker = ticker.upper()
    form_type = form_type.upper()
    
    conn = get_db_connection()
    doc_id = None
    
    try:
        # Step 1: Check if company exists in DB, otherwise fetch and add it
        company = models.get_company(conn, ticker)
        if not company:
            logger.info(f"Company {ticker} not found in DB. Fetching metadata from SEC EDGAR...")
            cik = get_cik_for_ticker(ticker)
            name = get_company_name_from_sec(ticker)
            models.add_company(conn, ticker, name, cik)
            logger.info(f"Registered company {ticker} ({name}, CIK: {cik}) in SQLite.")
            
        # Step 2: Download filing and register PENDING in SQLite
        logger.info(f"Downloading {form_type} filing for {ticker} (Year: {year})...")
        filing_meta = download_filing(ticker, form_type, year)
        
        doc_id = filing_meta["id"]
        
        # Add to SQLite DB as PENDING
        models.add_document(
            conn=conn,
            doc_id=doc_id,
            ticker=ticker,
            form_type=form_type,
            filing_date=filing_meta["filing_date"],
            accession_number=filing_meta["accession_number"],
            url=filing_meta["url"],
            file_path=filing_meta["file_path"],
            status="PENDING"
        )
        
        # Step 3: Parse raw text from downloaded filing file
        logger.info(f"Parsing document text from {filing_meta['file_path']}...")
        raw_text = parse_document(filing_meta["file_path"])
        if not raw_text.strip():
            raise ValueError("Parsed text is empty!")
            
        # Step 4: Chunk text
        chunks = chunk_text(
            text=raw_text,
            ticker=ticker,
            form_type=form_type,
            year=year,
            doc_id=doc_id
        )
        
        if not chunks:
            raise ValueError("No chunks generated from filing!")
            
        # Step 5: Embed chunks
        chunk_texts = [c["text"] for c in chunks]
        logger.info(f"Generating embeddings for {len(chunk_texts)} chunks...")
        embeddings = get_embeddings(chunk_texts)
        
        # Step 6: Upsert into ChromaDB
        logger.info(f"Storing chunks in ChromaDB...")
        upsert_chunks(chunks, embeddings)
        
        # Step 7: Update document status to PROCESSED
        processed_at = datetime.utcnow().isoformat()
        models.update_document_status(
            conn=conn,
            doc_id=doc_id,
            status="PROCESSED",
            processed_at=processed_at
        )
        logger.info(f"Successfully processed and indexed {ticker} {form_type} for {year}. Doc ID: {doc_id}")
        return doc_id
        
    except Exception as e:
        logger.error(f"Failed to ingest filing for {ticker} {form_type} {year}: {e}")
        if doc_id:
            try:
                models.update_document_status(conn, doc_id, "FAILED")
            except Exception as db_err:
                logger.error(f"Failed to update document status to FAILED in SQLite: {db_err}")
        raise e
    finally:
        conn.close()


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
    import hashlib
    from pathlib import Path
    from finsight.config import RAW_CACHE_DIR
    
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
                cik = f"MOCK{hashlib.md5(ticker.encode()).hexdigest()[:6]}"
                name = f"{ticker} Corp"
            models.add_company(conn, ticker, name, cik)
            logger.info(f"Registered company {ticker} ({name}, CIK: {cik}) in SQLite.")
            
        # Step 2: Save the uploaded file content to data/raw_filings/TRANSCRIPTS/ticker
        cache_dir = RAW_CACHE_DIR / "TRANSCRIPTS" / ticker
        cache_dir.mkdir(parents=True, exist_ok=True)
        
        # Save file to disk
        local_file_path = cache_dir / file_name
        with open(local_file_path, "wb") as f:
            f.write(file_content)
            
        # Generate accession number / doc ID
        file_hash = hashlib.md5(file_content).hexdigest()[:10]
        q_suffix = f"_{quarter_str}" if quarter_str else ""
        doc_id = f"{ticker}_{form_type}_{year}{q_suffix}_{file_hash}"
        accession_number = file_hash
        
        # Add to SQLite DB as PENDING
        filing_date = datetime.utcnow().strftime("%Y-%m-%d")
        models.add_document(
            conn=conn,
            doc_id=doc_id,
            ticker=ticker,
            form_type=form_type,
            filing_date=filing_date,
            accession_number=accession_number,
            url=f"LOCAL://{file_name}",
            file_path=str(local_file_path),
            status="PENDING"
        )
        
        # Step 3: Parse raw text from downloaded filing file
        logger.info(f"Parsing document text from {local_file_path}...")
        raw_text = parse_document(str(local_file_path))
        if not raw_text.strip():
            raise ValueError("Parsed text is empty!")
            
        # Step 4: Chunk text
        chunks = chunk_text(
            text=raw_text,
            ticker=ticker,
            form_type=form_type,
            year=year,
            doc_id=doc_id
        )
        
        if not chunks:
            raise ValueError("No chunks generated from transcript!")
            
        # Step 5: Embed chunks
        chunk_texts = [c["text"] for c in chunks]
        logger.info(f"Generating embeddings for {len(chunk_texts)} chunks...")
        embeddings = get_embeddings(chunk_texts)
        
        # Step 6: Upsert into ChromaDB
        logger.info(f"Storing chunks in ChromaDB...")
        upsert_chunks(chunks, embeddings)
        
        # Step 7: Update document status to PROCESSED
        processed_at = datetime.utcnow().isoformat()
        models.update_document_status(
            conn=conn,
            doc_id=doc_id,
            status="PROCESSED",
            processed_at=processed_at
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

