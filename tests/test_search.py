import pytest
from finsight.query import search


@pytest.fixture(autouse=True)
def force_fallback_reranker(monkeypatch):
    """Force MOCK_MODE so search_filings always uses the Normalized Score Fusion
    fallback rather than trying to load the real cross-encoder model."""
    monkeypatch.setattr(search, "MOCK_MODE", True)


def test_search_filings_merges_vector_and_keyword_candidates(monkeypatch, chunk_factory):
    vector_hits = [
        chunk_factory("v1", "Apple reported strong iPhone unit sales this quarter.", distance=0.2),
        chunk_factory("v2", "Services revenue continued to expand steadily.", distance=0.6),
    ]
    keyword_hits = [
        {**chunk_factory("v1", "Apple reported strong iPhone unit sales this quarter."), "bm25_score": 0.1},
        {**chunk_factory("b1", "Total company revenue growth accelerated compared to last year."), "bm25_score": 0.2},
    ]

    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[0.1, 0.2, 0.3]])
    monkeypatch.setattr(search, "query_similarity", lambda **kwargs: vector_hits)
    monkeypatch.setattr(search, "search_keywords", lambda *args, **kwargs: keyword_hits)

    results = search.search_filings("iPhone revenue growth", n_results=5)

    result_ids = {r["id"] for r in results}
    # v1 was retrieved by both searches and appears once in the final results.
    assert result_ids == {"v1", "v2", "b1"}
    assert len(results) == 3

    # Every returned result has the standardized shape expected by callers (search.py, generator.py, app.py).
    for r in results:
        assert set(r.keys()) == {"id", "text", "distance", "metadata"}


def test_search_filings_respects_n_results_cap(monkeypatch, chunk_factory):
    vector_hits = [chunk_factory(f"v{i}", f"chunk text {i}", distance=0.1 * i) for i in range(10)]

    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[0.1, 0.2, 0.3]])
    monkeypatch.setattr(search, "query_similarity", lambda **kwargs: vector_hits)
    monkeypatch.setattr(search, "search_keywords", lambda *args, **kwargs: [])

    results = search.search_filings("query", n_results=3)
    assert len(results) == 3


def test_search_filings_ranks_lower_distance_higher(monkeypatch, chunk_factory):
    # With no BM25 signal, ranking should follow vector distance alone (lower distance = more relevant = ranked first).
    vector_hits = [
        chunk_factory("far", "irrelevant content", distance=0.9),
        chunk_factory("near", "highly relevant content", distance=0.1),
    ]

    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[0.1, 0.2, 0.3]])
    monkeypatch.setattr(search, "query_similarity", lambda **kwargs: vector_hits)
    monkeypatch.setattr(search, "search_keywords", lambda *args, **kwargs: [])

    results = search.search_filings("query", n_results=5)
    assert [r["id"] for r in results] == ["near", "far"]


def test_search_filings_no_candidates_returns_empty_list(monkeypatch):
    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[0.1, 0.2, 0.3]])
    monkeypatch.setattr(search, "query_similarity", lambda **kwargs: [])
    monkeypatch.setattr(search, "search_keywords", lambda *args, **kwargs: [])

    assert search.search_filings("query", n_results=5) == []


def test_search_filings_survives_keyword_search_failure(monkeypatch, chunk_factory):
    vector_hits = [chunk_factory("v1", "Operating cash flow improved.", distance=0.2)]

    def boom(*args, **kwargs):
        raise RuntimeError("SQLite search is unavailable")

    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[0.1, 0.2, 0.3]])
    monkeypatch.setattr(search, "query_similarity", lambda **kwargs: vector_hits)
    monkeypatch.setattr(search, "search_keywords", boom)

    results = search.search_filings("keyword match", n_results=5)
    assert len(results) == 1
    assert results[0]["id"] == "v1"
