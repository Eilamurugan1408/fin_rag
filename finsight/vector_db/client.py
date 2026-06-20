import logging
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
            "page": chunk["page"]
        })
        
    logger.info(f"Upserting {len(ids)} documents into ChromaDB...")
    collection.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=documents,
        metadatas=metadatas
    )
    logger.info("ChromaDB upsert complete.")

def query_similarity(
    query_embedding: List[float],
    n_results: int = 8,
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None
) -> List[Dict[str, Any]]:
    """
    Performs similarity search in ChromaDB with optional metadata filtering.
    Returns list of chunks with distance and text.
    """
    collection = get_collection()
    
    # Build filter clause
    where_clause = {}
    filters = []
    
    if ticker:
        filters.append({"ticker": ticker.upper()})
    if form_type:
        filters.append({"form_type": form_type.upper()})
    if year:
        filters.append({"year": int(year)})
        
    if len(filters) == 1:
        where_clause = filters[0]
    elif len(filters) > 1:
        where_clause = {"$and": filters}
        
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
            "metadata": metadatas[i]
        })
        
    return formatted_results


def get_all_chunks(
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None
) -> List[Dict[str, Any]]:
    """
    Retrieves all chunks matching the optional metadata filters from ChromaDB.
    Returns list of chunks with text and metadata.
    """
    collection = get_collection()
    
    # Build filter clause
    where_clause = {}
    filters = []
    
    if ticker:
        filters.append({"ticker": ticker.upper()})
    if form_type:
        filters.append({"form_type": form_type.upper()})
    if year:
        filters.append({"year": int(year)})
        
    if len(filters) == 1:
        where_clause = filters[0]
    elif len(filters) > 1:
        where_clause = {"$and": filters}
        
    logger.info(f"Retrieving all chunks from ChromaDB. Filters: {where_clause}")
    
    query_args = {}
    if where_clause:
        query_args["where"] = where_clause
        
    results = collection.get(**query_args)
    
    formatted_results = []
    if not results or not results["ids"] or len(results["ids"]) == 0:
        return formatted_results
        
    ids = results["ids"]
    documents = results["documents"]
    metadatas = results["metadatas"]
    
    for i in range(len(ids)):
        formatted_results.append({
            "id": ids[i],
            "text": documents[i],
            "distance": 0.0,  # Standardize structure, distance is 0.0 for non-vector retrieval
            "metadata": metadatas[i]
        })
        
    return formatted_results

