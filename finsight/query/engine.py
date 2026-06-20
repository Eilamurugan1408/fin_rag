import logging
from typing import Dict, Any, Optional
from finsight.query.search import search_filings
from finsight.query.generator import generate_answer

logger = logging.getLogger(__name__)

def query_rag_engine(
    query: str,
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None,
    n_results: int = 8
) -> Dict[str, Any]:
    """
    Coordinates the RAG search and generation workflow.
    Retrieves matching chunks, formats them, and calls the generator.
    Returns a dict containing the generated 'answer' and the list of retrieved 'chunks'.
    """
    logger.info(f"Querying RAG Engine for query: '{query}'")
    
    # Retrieve matching context chunks
    chunks = search_filings(
        query=query,
        n_results=n_results,
        ticker=ticker,
        form_type=form_type,
        year=year
    )
    
    # Handle the empty case immediately
    if not chunks:
        return {
            "answer": "Insufficient data in index.",
            "chunks": []
        }
        
    # Generate the answer using retrieved chunks
    answer = generate_answer(query, chunks)
    
    return {
        "answer": answer,
        "chunks": chunks
    }
