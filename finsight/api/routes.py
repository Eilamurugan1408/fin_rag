import json
import logging
from contextlib import closing
from hashlib import sha256
from typing import Optional, List, Dict, Any
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Query, File, UploadFile, Form
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import AliasChoices, BaseModel, Field
from requests import RequestException

from finsight.database.connection import get_db_connection
from finsight.database.keyword_index import get_published_keyword_chunk
from finsight.database import models
from finsight.financials import Calculation, CalculationUnavailable, CompanyPeriod, Comparison, calculate, compare_companies
from finsight.ingestion.edgar_client import SECRequestError
from finsight.ingestion import jobs
from finsight.query.engine import query_rag_engine, query_rag_engine_stream
from finsight.query.generator import format_source_label
from finsight.vector_db.client import get_chunk

logger = logging.getLogger(__name__)

router = APIRouter()

# --- Pydantic Schemas ---

class IngestRequest(BaseModel):
    ticker: str = Field(..., description="Ticker symbol of the company, e.g. AAPL")
    form_type: str = Field("10-K", description="Form type, either '10-K' or '10-Q'")
    fiscal_year: int = Field(ge=1900, le=9998, validation_alias=AliasChoices("fiscal_year", "year"))
    fiscal_quarter: Optional[int] = Field(None, ge=1, le=3, validation_alias=AliasChoices("fiscal_quarter", "quarter"))

class QueryRequest(BaseModel):
    query: str = Field(..., description="Financial question to ask")
    ticker: Optional[str] = Field(None, description="Optional ticker filter, e.g. TSLA")
    form_type: Optional[str] = Field(None, description="Optional form type filter, e.g. 10-K, 10-Q, or TRANSCRIPT")
    year: Optional[int] = Field(None, description="Legacy filing year filter")
    fiscal_year: Optional[int] = Field(None, ge=1900, le=9998)
    fiscal_quarter: Optional[int] = Field(None, ge=1, le=4, validation_alias=AliasChoices("fiscal_quarter", "quarter"))
    n_results: int = Field(8, description="Number of source chunks to retrieve")


class FiscalSelection(BaseModel):
    ticker: str = Field(min_length=1, max_length=20)
    fiscal_year: int = Field(ge=1900, le=9998)
    fiscal_quarter: Optional[int] = Field(None, ge=1, le=4)


class CalculationRequest(FiscalSelection):
    calculation: Calculation
    comparison: Comparison = "yoy"


class CompanyComparisonRequest(BaseModel):
    companies: tuple[FiscalSelection, FiscalSelection]
    calculation: Calculation
    comparison: Comparison = "yoy"

# --- API Endpoints ---

@router.get("/health")
def health_check():
    return {"status": "healthy", "service": "FinSight AI"}


@router.post("/api/v1/financials/calculate")
def calculate_financials(request: CalculationRequest):
    try:
        return calculate(**request.model_dump())
    except CalculationUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (SECRequestError, RequestException, RuntimeError) as exc:
        logger.warning("Unable to load SEC XBRL data for %s: %s", request.ticker, exc)
        raise HTTPException(status_code=502, detail="Unable to retrieve SEC XBRL data.") from exc


@router.post("/api/v1/financials/compare")
def compare_financials(request: CompanyComparisonRequest):
    first, second = request.companies
    companies = CompanyPeriod(**first.model_dump()), CompanyPeriod(**second.model_dump())
    try:
        return compare_companies(companies, request.calculation, request.comparison)
    except CalculationUnavailable as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post("/api/v1/ingest")
def trigger_ingest(request: IngestRequest):
    ticker = request.ticker.strip().upper()
    form_type = request.form_type.upper()
    fiscal_year = request.fiscal_year
    
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker symbol is required.")
    if form_type not in ["10-K", "10-Q"]:
        raise HTTPException(status_code=400, detail="form_type must be either '10-K' or '10-Q'")
    if request.fiscal_quarter is not None and form_type != "10-Q":
        raise HTTPException(status_code=400, detail="Quarter selection is available for 10-Q filings.")

    job_id = jobs.submit_job(ticker, form_type, fiscal_year, request.fiscal_quarter)
    period = f"FY{fiscal_year}"
    if request.fiscal_quarter is not None:
        period += f" Q{request.fiscal_quarter}"
    return {
        "status": "processing",
        "job_id": job_id,
        "message": f"Ingestion queued for {ticker} {form_type} {period}."
    }

@router.post("/api/v1/ingest/transcript", status_code=202)
def ingest_transcript(
    ticker: str = Form(..., description="Ticker symbol of the company, e.g. AAPL"),
    year: int = Form(..., ge=1900, le=9998, description="Transcript fiscal year, e.g. 2024"),
    quarter: Optional[int] = Form(None, ge=1, le=4, description="Transcript fiscal quarter"),
    file: UploadFile = File(...)
):
    ticker = ticker.upper().strip()
    if not ticker:
        raise HTTPException(status_code=400, detail="Ticker symbol is required.")
    if not file.filename or not file.filename.lower().endswith((".pdf", ".txt")):
        raise HTTPException(status_code=400, detail="File must be a PDF or TXT document.")

    job_id = jobs.submit_job(
        ticker, "TRANSCRIPT", year, quarter, file_name=file.filename, file_content=file.file.read(),
    )
    return {"status": "processing", "job_id": job_id, "message": f"Transcript queued for {ticker} FY{year}."}


@router.get("/api/v1/ingest/jobs")
def list_ingestion_jobs(limit: int = Query(20, ge=1, le=100)):
    return {"jobs": jobs.list_jobs(limit)}


@router.get("/api/v1/ingest/jobs/{job_id}")
def get_ingestion_job(job_id: str):
    job = jobs.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")
    return job


@router.post("/api/v1/ingest/jobs/{job_id}/retry")
def retry_ingestion_job(job_id: str):
    active_id = jobs.retry_job(job_id)
    if active_id is None:
        raise HTTPException(status_code=404, detail="Ingestion job not found.")
    return {"job_id": active_id}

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
def get_documents(
    ticker: Optional[str] = Query(None, description="Filter documents by ticker"),
    fiscal_year: Optional[int] = Query(None, ge=1900, le=9998),
    fiscal_quarter: Optional[int] = Query(None, ge=1, le=4),
):
    conn = get_db_connection()
    try:
        documents = models.list_documents(conn, ticker, fiscal_year, fiscal_quarter)
        return {"documents": documents}
    except Exception as e:
        logger.error(f"Error fetching documents: {e}")
        raise HTTPException(status_code=500, detail="Database error fetching documents.")
    finally:
        conn.close()

def _passage_text(chunk: Dict[str, Any]) -> str:
    meta = chunk["metadata"]
    source = format_source_label(meta)
    page = meta.get("page")
    if page:
        source += f", p. {page}"
    return f"{source}\n\n{chunk['text']}"


def _source_version(passage: str) -> str:
    return sha256(passage.encode("utf-8")).hexdigest()


def _with_source_links(chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    linked_chunks = []
    for chunk in chunks:
        params = urlencode({"chunk_id": chunk["id"], "version": _source_version(_passage_text(chunk))})
        linked_chunks.append({**chunk, "source_url": f"/api/v1/sources?{params}"})
    return linked_chunks


@router.get("/api/v1/sources", response_class=PlainTextResponse)
def get_source_passage(chunk_id: str, version: str):
    chunk = get_published_keyword_chunk(chunk_id) or get_chunk(chunk_id)
    if chunk is not None:
        with closing(get_db_connection()) as conn:
            document = models.get_document(conn, chunk["metadata"]["doc_id"])
        if document and document["status"] in ("PENDING", "FAILED"):
            raise HTTPException(status_code=404, detail="This source passage is not available.")
        passage = _passage_text(chunk)
        if _source_version(passage) == version:
            return passage
    raise HTTPException(status_code=404, detail="This source passage is no longer in the index.")


@router.post("/api/v1/query")
def run_query(request: QueryRequest):
    try:
        res = query_rag_engine(
            query=request.query,
            ticker=request.ticker,
            form_type=request.form_type,
            year=request.year,
            fiscal_year=request.fiscal_year,
            fiscal_quarter=request.fiscal_quarter,
            n_results=request.n_results
        )
        return {**res, "chunks": _with_source_links(res["chunks"])}
    except Exception as e:
        logger.error(f"Error querying RAG engine: {e}")
        raise HTTPException(status_code=500, detail=str(e))

def _sse_event(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"

@router.post("/api/v1/query/stream")
def run_query_stream(request: QueryRequest):
    """
    Server-Sent Events (SSE) variant of /api/v1/query. Streams:
    - one 'sources' event with the retrieved chunks
    - a series of 'token' events with generated text deltas
    - a final 'done' event, or an 'error' event if generation fails mid-stream
    """
    def event_generator():
        try:
            for item in query_rag_engine_stream(
                query=request.query,
                ticker=request.ticker,
                form_type=request.form_type,
                year=request.year,
                fiscal_year=request.fiscal_year,
                fiscal_quarter=request.fiscal_quarter,
                n_results=request.n_results
            ):
                if item["type"] == "sources":
                    yield _sse_event("sources", {"chunks": _with_source_links(item["chunks"])})
                elif item["type"] == "token":
                    yield _sse_event("token", {"text": item["text"]})
                elif item["type"] == "done":
                    yield _sse_event("done", {})
        except Exception as e:
            logger.error(f"Error streaming RAG query: {e}")
            yield _sse_event("error", {"detail": str(e)})

    return StreamingResponse(event_generator(), media_type="text/event-stream")
