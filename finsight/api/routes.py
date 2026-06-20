import logging
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, File, UploadFile, Form
from pydantic import BaseModel, Field

from finsight.database.connection import get_db_connection
from finsight.database import models
from finsight.ingestion.pipeline import ingest_ticker_filing
from finsight.query.engine import query_rag_engine

logger = logging.getLogger(__name__)

router = APIRouter()

# --- Pydantic Schemas ---

class IngestRequest(BaseModel):
    ticker: str = Field(..., description="Ticker symbol of the company, e.g. AAPL")
    form_type: str = Field("10-K", description="Form type, either '10-K' or '10-Q'")
    year: int = Field(..., description="Filing year, e.g. 2024")

class QueryRequest(BaseModel):
    query: str = Field(..., description="Financial question to ask")
    ticker: Optional[str] = Field(None, description="Optional ticker filter, e.g. TSLA")
    form_type: Optional[str] = Field(None, description="Optional form type filter, e.g. 10-K, 10-Q, or TRANSCRIPT")
    year: Optional[int] = Field(None, description="Optional year filter, e.g. 2024")
    n_results: int = Field(8, description="Number of source chunks to retrieve")

# --- Ingestion Task ---
def run_ingestion_background(ticker: str, form_type: str, year: int):
    try:
        ingest_ticker_filing(ticker, form_type, year)
    except Exception as e:
        logger.error(f"Background ingestion failed for {ticker} {form_type} {year}: {e}")

# --- API Endpoints ---

@router.get("/health")
def health_check():
    return {"status": "healthy", "service": "FinSight AI"}

@router.post("/api/v1/ingest")
def trigger_ingest(request: IngestRequest, background_tasks: BackgroundTasks):
    ticker = request.ticker.upper()
    form_type = request.form_type.upper()
    year = request.year
    
    if form_type not in ["10-K", "10-Q"]:
        raise HTTPException(status_code=400, detail="form_type must be either '10-K' or '10-Q'")
        
    background_tasks.add_task(run_ingestion_background, ticker, form_type, year)
    return {
        "status": "processing",
        "message": f"Background ingestion started for {ticker} {form_type} {year}."
    }

@router.post("/api/v1/ingest/transcript")
def ingest_transcript(
    ticker: str = Form(..., description="Ticker symbol of the company, e.g. AAPL"),
    year: int = Form(..., description="Filing/transcript year, e.g. 2024"),
    quarter: Optional[int] = Form(None, description="Filing/transcript quarter, e.g. 1, 2, 3, 4"),
    file: UploadFile = File(...)
):
    ticker = ticker.upper().strip()
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker symbol is required.")
    if not file.filename.lower().endswith((".pdf", ".txt")):
        raise HTTPException(status_code=400, detail="File must be a PDF or TXT document.")
        
    try:
        file_content = file.file.read()
        from finsight.ingestion.pipeline import ingest_transcript_file
        
        doc_id = ingest_transcript_file(
            ticker=ticker,
            year=year,
            quarter=quarter,
            file_name=file.filename,
            file_content=file_content
        )
        return {
            "status": "success",
            "doc_id": doc_id,
            "message": f"Successfully ingested transcript for {ticker} {year}."
        }
    except Exception as e:
        logger.error(f"Transcript ingestion failed for {ticker} {year}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/api/v1/companies")
def get_companies():
    conn = get_db_connection()
    try:
        companies = models.list_companies(conn)
        return {"companies": companies}
    except Exception as e:
        logger.error(f"Error fetching companies: {e}")
        raise HTTPException(status_code=500, detail="Database error fetching companies.")
    finally:
        conn.close()

@router.get("/api/v1/documents")
def get_documents(ticker: Optional[str] = Query(None, description="Filter documents by ticker")):
    conn = get_db_connection()
    try:
        documents = models.list_documents(conn, ticker=ticker)
        return {"documents": documents}
    except Exception as e:
        logger.error(f"Error fetching documents: {e}")
        raise HTTPException(status_code=500, detail="Database error fetching documents.")
    finally:
        conn.close()

@router.post("/api/v1/query")
def run_query(request: QueryRequest):
    try:
        res = query_rag_engine(
            query=request.query,
            ticker=request.ticker,
            form_type=request.form_type,
            year=request.year,
            n_results=request.n_results
        )
        return res
    except Exception as e:
        logger.error(f"Error querying RAG engine: {e}")
        raise HTTPException(status_code=500, detail=str(e))
