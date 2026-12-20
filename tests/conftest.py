import sys
from pathlib import Path

# Ensure the repo root is importable as `finsight` regardless of how pytest is invoked.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


def make_chunk(chunk_id, text, ticker="AAPL", form_type="10-K", year=2024, page=1, distance=0.5, bm25_score=0.0):
    """Builds a chunk dict matching the shape produced by vector_db.client / chunker."""
    return {
        "id": chunk_id,
        "text": text,
        "distance": distance,
        "metadata": {
            "doc_id": f"{ticker}_{form_type}_{year}",
            "ticker": ticker,
            "form_type": form_type,
            "year": year,
            "chunk_index": 0,
            "page": page,
        },
    }


@pytest.fixture
def chunk_factory():
    return make_chunk


@pytest.fixture
def temp_sqlite_db(tmp_path, monkeypatch):
    """Points finsight.database.connection at an isolated SQLite file and initializes its schema."""
    from finsight.database import connection

    db_path = tmp_path / "test_finsight.db"
    monkeypatch.setattr(connection, "SQLITE_DB_PATH_ABS", db_path)
    connection.init_db()
    return db_path
