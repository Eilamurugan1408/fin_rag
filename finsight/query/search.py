import logging
from typing import List, Dict, Any, Optional
from finsight.ingestion.embedder import get_embeddings
from finsight.database.keyword_index import search_keywords
from finsight.vector_db.client import query_similarity
from finsight.config import MOCK_MODE

logger = logging.getLogger(__name__)

# Cache cross encoder to avoid reloading it on every query
_cross_encoder = None
_cross_encoder_failed = False

def search_filings(
    query: str,
    n_results: int = 8,
    ticker: Optional[str] = None,
    form_type: Optional[str] = None,
    year: Optional[int] = None,
    fiscal_year: Optional[int] = None,
    fiscal_quarter: Optional[int] = None,
    excluded_document_ids: Optional[list[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Retrieves most relevant chunks using hybrid search (vector similarity + SQLite FTS5 keyword search),
    merges them, and reranks them using a Cross-Encoder (or fallback score fusion reranker).
    """
    logger.info(f"Hybrid searching filings for query: '{query}' (ticker={ticker}, form={form_type}, year={year})")
    
    # We fetch more candidates than n_results to allow effective reranking
    candidate_limit = max(15, n_results * 2)
    filters = {
        "ticker": ticker, "form_type": form_type, "year": year,
        "fiscal_year": fiscal_year, "fiscal_quarter": fiscal_quarter,
        "excluded_document_ids": excluded_document_ids,
    }
    
    # --- 1. Vector Similarity Search ---
    vector_candidates = []
    try:
        query_embeddings = get_embeddings([query])
        if query_embeddings:
            query_vector = query_embeddings[0]
            vector_candidates = query_similarity(
                query_embedding=query_vector,
                n_results=candidate_limit,
                **filters,
            )
    except Exception as e:
        logger.error(f"Vector similarity search failed: {e}")
        
    # --- 2. SQLite FTS5 Keyword Search ---
    bm25_candidates = []
    try:
        bm25_candidates = search_keywords(query, n_results=candidate_limit, **filters)
    except Exception as e:
        logger.error(f"Keyword search failed: {e}")

    # --- 3. Merge Candidates ---
    merged_map = {}
    
    # Helper to clean distances (cosine distance is usually [0, 2])
    # For fusion reranker, we want similarity score: 1.0 - distance
    for vc in vector_candidates:
        cid = vc["id"]
        merged_map[cid] = {
            "id": cid,
            "text": vc["text"],
            "metadata": vc["metadata"],
            "distance": vc["distance"],
            "bm25_score": 0.0
        }
        
    for bc in bm25_candidates:
        cid = bc["id"]
        if cid in merged_map:
            merged_map[cid]["bm25_score"] = bc["bm25_score"]
        else:
            merged_map[cid] = {
                "id": cid,
                "text": bc["text"],
                "metadata": bc["metadata"],
                "distance": 1.0,  # Default neutral distance for BM25-only matches
                "bm25_score": bc["bm25_score"]
            }
            
    candidates = list(merged_map.values())
    if not candidates:
        return []
        
    # --- 4. Rerank Candidates ---
    reranked = []
    global _cross_encoder, _cross_encoder_failed
    
    # Try using local Cross-Encoder if loaded or loadable
    if not MOCK_MODE and not _cross_encoder_failed:
        try:
            if _cross_encoder is None:
                from sentence_transformers import CrossEncoder
                logger.info("Initializing Cross-Encoder model cross-encoder/ms-marco-MiniLM-L-6-v2...")
                _cross_encoder = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
                
            # Score pairs
            pairs = [(query, c["text"]) for c in candidates]
            scores = _cross_encoder.predict(pairs)
            
            # Attach rerank score and sort
            for idx, c in enumerate(candidates):
                c["rerank_score"] = float(scores[idx])
                
            candidates.sort(key=lambda x: x["rerank_score"], reverse=True)
            reranked = candidates
            logger.info("Reranking completed using Cross-Encoder model.")
            
        except Exception as e:
            logger.warning(f"Cross-Encoder reranking failed/unavailable: {e}. Falling back to Normalized Score Fusion.")
            _cross_encoder_failed = True  # Avoid retrying load on future requests
            
    # Fallback Reranking: Normalized Score Fusion
    if not reranked:
        # Get bounds for normalization
        distances = [c["distance"] for c in candidates if c["distance"] is not None]
        bm25_scores = [c["bm25_score"] for c in candidates if c["bm25_score"] is not None]
        
        min_dist = min(distances) if distances else 0.0
        max_dist = max(distances) if distances else 1.0
        dist_range = max_dist - min_dist if max_dist != min_dist else 1.0
        
        max_bm25 = max(bm25_scores) if bm25_scores else 1.0
        
        for c in candidates:
            # 1. Normalize Vector Distance to similarity score [0, 1]
            # Lower distance means higher similarity
            norm_vector = 1.0 - ((c["distance"] - min_dist) / dist_range) if dist_range > 0 else 0.5
            
            # 2. Normalize BM25 Score to [0, 1]
            norm_bm25 = c["bm25_score"] / max_bm25 if max_bm25 > 0 else 0.0
            
            # Combine scores (50% vector, 50% BM25 keyword)
            c["rerank_score"] = 0.5 * norm_vector + 0.5 * norm_bm25
            
        candidates.sort(key=lambda x: x["rerank_score"], reverse=True)
        reranked = candidates
        logger.info("Reranking completed using Normalized Score Fusion.")
        
    # --- 5. Return top-K ---
    final_results = []
    for c in reranked[:n_results]:
        # Return standardized structure
        final_results.append({
            "id": c["id"],
            "text": c["text"],
            "distance": c["distance"], # Preserve vector distance for display
            "metadata": c["metadata"]
        })
        
    logger.info(f"Hybrid search complete. Retrieved {len(final_results)} reranked chunks.")
    return final_results

