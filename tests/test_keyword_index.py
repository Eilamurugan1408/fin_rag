from contextlib import closing

import chromadb
from fastapi.testclient import TestClient

from finsight.api.main import app
from finsight.api import routes
from finsight.database import connection, models
from finsight.database.keyword_index import replace_document_keywords, search_keywords
from finsight.query import generator, search
from finsight.vector_db import client as vector_db


def test_existing_chroma_chunks_are_searchable_after_startup_without_scanning_chroma(
    temp_sqlite_db, tmp_path, monkeypatch,
):
    monkeypatch.setattr(vector_db, "_chroma_client", chromadb.PersistentClient(path=str(tmp_path / "chroma")))
    monkeypatch.setattr(search, "MOCK_MODE", True)
    monkeypatch.setattr(generator, "MOCK_MODE", True)
    with closing(connection.get_db_connection()) as conn:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")
        for quarter in (1, 2, 3):
            models.add_document(
                conn, f"q{quarter}", "AAPL", "10-Q", "2025-01-01", f"acc-{quarter}", "", "",
                status="FAILED" if quarter == 3 else "PROCESSED", fiscal_year=2024, fiscal_quarter=quarter,
            )
    vector_db.upsert_chunks([
        {
            "id": f"q{quarter}_chunk_0", "doc_id": f"q{quarter}", "text": f"Liquidity reached {quarter} billion.",
            "ticker": "AAPL", "form_type": "10-Q", "year": 2025,
            "fiscal_year": 2024, "fiscal_quarter": quarter, "chunk_index": 0, "page": 2,
        }
        for quarter in (1, 2, 3)
    ], [[1.0, 0.0]] * 3)

    def unavailable(*args, **kwargs):
        raise RuntimeError("Query must use the persisted keyword index")

    with TestClient(app) as client:
        monkeypatch.setattr(search, "get_embeddings", unavailable)
        monkeypatch.setattr(search, "get_all_chunks", unavailable, raising=False)
        monkeypatch.setattr(vector_db, "get_all_chunks", unavailable)
        payload = {"query": 'liquidity AND "unclosed', "ticker": "aapl", "form_type": "10-q", "fiscal_year": 2024}
        response = client.post("/api/v1/query", json=payload)
        assert response.status_code == 200
        assert {chunk["id"] for chunk in response.json()["chunks"]} == {"q1_chunk_0", "q2_chunk_0"}

    with TestClient(app) as restarted:
        response = restarted.post("/api/v1/query", json={**payload, "fiscal_quarter": 2, "year": 2025})
        assert response.status_code == 200
        chunk, = response.json()["chunks"]
        assert (chunk["id"], chunk["metadata"]["page"]) == ("q2_chunk_0", 2)
        monkeypatch.setattr(routes, "get_chunk", unavailable)
        assert restarted.get(chunk["source_url"]).status_code == 200
        assert restarted.post("/api/v1/query", json={**payload, "year": 2024}).json()["chunks"] == []


def test_index_ranks_top_matches_and_removes_old_postings_on_replacement(temp_sqlite_db):
    def passage(index, text):
        return {
            "id": f"q1_chunk_{index}", "doc_id": "q1", "text": text, "ticker": "AAPL",
            "form_type": "10-Q", "year": 2025, "fiscal_year": 2024, "fiscal_quarter": 1,
            "chunk_index": index, "page": 2,
        }

    with closing(connection.get_db_connection()) as conn, conn:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")
        models.add_document(conn, "q1", "AAPL", "10-Q", "2025-01-01", "acc", "", "", status="PROCESSED")
        replace_document_keywords(conn, "q1", [
            passage(0, "Liquidity improved once the company refinanced its credit facilities."),
            passage(1, "Liquidity improved. Liquidity reached a record."),
        ])

    best, = search_keywords('"Liquidity!"', n_results=1, fiscal_year=2024, fiscal_quarter=1)
    assert best["id"] == "q1_chunk_1"
    assert search_keywords('"…?"') == []

    replacement = passage(0, "Solvency improved.")
    with closing(connection.get_db_connection()) as conn, conn:
        replace_document_keywords(conn, "q1", [replacement])
        replace_document_keywords(conn, "q1", [replacement])
    assert search_keywords("liquidity") == []
    result, = search_keywords("solvency")
    assert (result["id"], result["text"]) == ("q1_chunk_0", "Solvency improved.")

    with closing(connection.get_db_connection()) as conn:
        models.update_document_status(conn, "q1", "PENDING")
        assert search_keywords("solvency") == []
        models.update_document_status(conn, "q1", "PROCESSED")
        assert len(search_keywords("solvency")) == 1

    with closing(connection.get_db_connection()) as conn, conn:
        conn.execute("DELETE FROM documents WHERE id = ?", ("q1",))
    assert search_keywords("solvency") == []
