import logging
from collections.abc import Iterator
import chromadb
from typing import List, Dict, Any, Optional
from finsight.config import CHROMA_DB_PATH_ABS

logger = logging.getLogger(__name__)

_chroma_client = None

def get_chroma_client():
    """Returns a singleton Chroma persistent client."""
    global _chroma_client
    if _chroma_client is None:
        logger.info(f"Initializing ChromaDB persistent client at {CHROMA_DB_PATH_ABS}")
        _chroma_client = chromadb.PersistentClient(path=str(CHROMA_DB_PATH_ABS))
    return _chroma_client

def get_collection():
    """Returns or creates the main filings collection in ChromaDB."""
    client = get_chroma_client()
    # Using cosine similarity as it works best for text embeddings comparison
    return client.get_or_create_collection(
        name="finsight_filings",
        metadata={"hnsw:space": "cosine"}
    )

def upsert_chunks(chunks: List[Dict[str, Any]], embeddings: List[List[float]]):
    """
    Upserts chunk texts, embeddings, and metadata into ChromaDB.
    """
    if not chunks:
        return
        
    collection = get_collection()
    
    ids = []
    documents = []
    metadatas = []
    
    for chunk in chunks:
        ids.append(chunk["id"])
        documents.append(chunk["text"])
        metadatas.append({
            "doc_id": chunk["doc_id"],
            "ticker": chunk["ticker"],
            "form_type": chunk["form_type"],
            "year": chunk["year"],
            "chunk_index": chunk["chunk_index"],
            "pdf_page": chunk["page"],
            **{
                key: chunk[key]
                for key in ("accession_number", "filing_date", "report_date", "fiscal_year", "fiscal_quarter")
                if key in chunk
            },
        })
        
    logger.info(f"Upserting {len(ids)} documents into ChromaDB...")
    collection.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=documents,
        metadatas=metadatas
    )
    logger.info("ChromaDB upsert complete.")


def replace_document_chunks(doc_id: str, chunks: List[Dict[str, Any]], embeddings: List[List[float]]):
    """Index the new passages, then remove obsolete chunks left by an earlier ingestion."""
    upsert_chunks(chunks, embeddings)
    collection = get_collection()
    indexed_ids = collection.get(where={"doc_id": doc_id}, include=[])["ids"]
    current_ids = {chunk["id"] for chunk in chunks}
    obsolete_ids = [chunk_id for chunk_id in indexed_ids if chunk_id not in current_ids]
    if obsolete_ids:
        collection.delete(ids=obsolete_ids)


def _source_metadata(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Expose page numbers from page-bounded indexing and suppress legacy guesses."""
    source = dict(metadata)
    source["page"] = source.pop("pdf_page", 0)
    return source


def get_chunk(chunk_id: str) -> Optional[Dict[str, Any]]:
    """Look up one indexed passage by its exact chunk ID."""
    result = get_collection().get(ids=[chunk_id])
    if not result["ids"]:
        return None
    return {
        "id": result["ids"][0],
        "text": result["documents"][0],
        "metadata": _source_metadata(result["metadatas"][0]),
    }


def _chunk_filter(ticker, form_type, year, fiscal_year, fiscal_quarter, excluded_document_ids) -> Dict[str, Any]:
    filters = [
        {key: value}
        for key, value in (
            ("ticker", ticker.upper() if ticker else None),
            ("form_type", form_type.upper() if form_type else None),
            ("year", int(year) if year is not None else None),
            ("fiscal_year", fiscal_year),
            ("fiscal_quarter", fiscal_quarter),
        )
        if value is not None
    ]
    if excluded_document_ids:
        filters.append({"doc_id": {"$nin": excluded_document_ids}})
    if len(filters) > 1:
        return {"$and": filters}
    return filters[0] if filters else {}


def query_similarity(
    query_embedding: List[float],
    n_results: int = 8,
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None,
    fiscal_year: Optional[int] = None,
    fiscal_quarter: Optional[int] = None,
    excluded_document_ids: Optional[list[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Performs similarity search in ChromaDB with optional metadata filtering.
    Returns list of chunks with distance and text.
    """
    collection = get_collection()
    
    where_clause = _chunk_filter(ticker, form_type, year, fiscal_year, fiscal_quarter, excluded_document_ids)
        
    logger.info(f"Querying ChromaDB for nearest {n_results} chunks. Filters: {where_clause}")
    
    query_args = {
        "query_embeddings": [query_embedding],
        "n_results": n_results
    }
    if where_clause:
        query_args["where"] = where_clause
        
    results = collection.query(**query_args)
    
    formatted_results = []
    if not results or not results["ids"] or len(results["ids"][0]) == 0:
        return formatted_results
        
    # Standardize result structure
    ids = results["ids"][0]
    distances = results["distances"][0] if results.get("distances") else [0.0] * len(ids)
    documents = results["documents"][0]
    metadatas = results["metadatas"][0]
    
    for i in range(len(ids)):
        formatted_results.append({
            "id": ids[i],
            "text": documents[i],
            "distance": distances[i],
            "metadata": _source_metadata(metadatas[i])
        })
        
    return formatted_results


def get_all_chunks(
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None,
    fiscal_year: Optional[int] = None,
    fiscal_quarter: Optional[int] = None,
    excluded_document_ids: Optional[list[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Retrieves all chunks matching the optional metadata filters from ChromaDB.
    Returns list of chunks with text and metadata.
    """
    collection = get_collection()
    
    where_clause = _chunk_filter(ticker, form_type, year, fiscal_year, fiscal_quarter, excluded_document_ids)
        
    logger.info(f"Retrieving all chunks from ChromaDB. Filters: {where_clause}")
    
    query_args = {}
    if where_clause:
        query_args["where"] = where_clause
        
    return list(_stored_chunks(collection.get(**query_args)))


def _stored_chunks(results) -> Iterator[Dict[str, Any]]:
    for index, chunk_id in enumerate(results["ids"]):
        yield {
            "id": chunk_id,
            "text": results["documents"][index],
            "distance": 0.0,
            "metadata": _source_metadata(results["metadatas"][index]),
        }


def iter_document_chunks(doc_ids: list[str], batch_size: int = 500) -> Iterator[Dict[str, Any]]:
    """Stream stored passages for catalog documents during a keyword index migration."""
    if not doc_ids:
        return
    collection = get_collection()
    offset = 0
    while True:
        results = collection.get(
            where={"doc_id": {"$in": doc_ids}}, include=["documents", "metadatas"],
            limit=batch_size, offset=offset,
        )
        yield from _stored_chunks(results)
        if len(results["ids"]) < batch_size:
            return
        offset += batch_size

