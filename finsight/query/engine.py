import logging
from contextlib import closing
from typing import Dict, Any, Iterator, Optional
from finsight.database.connection import get_db_connection
from finsight.database.models import incomplete_document_ids
from finsight.query.claims import ABSTENTION
from finsight.query.search import search_filings
from finsight.query.generator import generate_answer, generate_answer_stream

logger = logging.getLogger(__name__)


def _retrieve(query, ticker, form_type, year, n_results, fiscal_year, fiscal_quarter):
    with closing(get_db_connection()) as conn:
        excluded = incomplete_document_ids(conn)
    return search_filings(
        query=query,
        n_results=n_results,
        ticker=ticker,
        form_type=form_type,
        year=year,
        fiscal_year=fiscal_year,
        fiscal_quarter=fiscal_quarter,
        excluded_document_ids=excluded,
    )


def query_rag_engine(
    query: str,
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None,
    n_results: int = 8,
    fiscal_year: Optional[int] = None,
    fiscal_quarter: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Coordinates the RAG search and generation workflow.
    Retrieves matching chunks, formats them, and calls the generator.
    Returns a dict containing the generated 'answer' and the list of retrieved 'chunks'.
    """
    logger.info(f"Querying RAG Engine for query: '{query}'")
    
    # Retrieve matching context chunks
    chunks = _retrieve(query, ticker, form_type, year, n_results, fiscal_year, fiscal_quarter)
    
    # Handle the empty case immediately
    if not chunks:
        return {
            "answer": ABSTENTION,
            "chunks": []
        }
        
    # Generate the answer using retrieved chunks
    answer = generate_answer(query, chunks)

    return {
        "answer": answer,
        "chunks": chunks
    }

def query_rag_engine_stream(
    query: str,
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None,
    n_results: int = 8,
    fiscal_year: Optional[int] = None,
    fiscal_quarter: Optional[int] = None,
) -> Iterator[Dict[str, Any]]:
    """
    Streaming variant of query_rag_engine. Yields transport-agnostic event dicts:
    - {"type": "sources", "chunks": [...]}  emitted once, immediately after retrieval
    - {"type": "token", "text": "..."}      emitted for each generated text delta
    - {"type": "done"}                      emitted once, after generation completes
    """
    logger.info(f"Streaming RAG Engine query: '{query}'")

    chunks = _retrieve(query, ticker, form_type, year, n_results, fiscal_year, fiscal_quarter)

    yield {"type": "sources", "chunks": chunks}

    if not chunks:
        yield {"type": "token", "text": ABSTENTION}
        yield {"type": "done"}
        return

    for delta in generate_answer_stream(query, chunks):
        yield {"type": "token", "text": delta}

    yield {"type": "done"}
