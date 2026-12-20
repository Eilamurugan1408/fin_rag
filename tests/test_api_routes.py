import io
import json
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(temp_sqlite_db):
    from finsight.api.main import app
    with TestClient(app) as c:
        yield c


def test_health_check(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "healthy", "service": "FinSight AI"}


def test_companies_empty_on_fresh_db(client):
    resp = client.get("/api/v1/companies")
    assert resp.status_code == 200
    assert resp.json() == {"companies": []}


def test_documents_empty_on_fresh_db(client):
    resp = client.get("/api/v1/documents")
    assert resp.status_code == 200
    assert resp.json() == {"documents": []}


def test_ingest_rejects_invalid_form_type(client):
    resp = client.post("/api/v1/ingest", json={"ticker": "AAPL", "form_type": "8-K", "year": 2024})
    assert resp.status_code == 400


def test_ingest_valid_request_persists_normalized_input(client, monkeypatch):
    from finsight.ingestion import pipeline

    monkeypatch.setattr(pipeline, "ingest_ticker_filings", lambda *args: ["filing-doc"])

    resp = client.post("/api/v1/ingest", json={"ticker": "aapl", "form_type": "10-k", "year": 2024})
    assert resp.status_code == 200
    assert resp.json()["status"] == "processing"
    job = client.get(f"/api/v1/ingest/jobs/{resp.json()['job_id']}").json()
    assert (job["ticker"], job["form_type"], job["fiscal_year"], job["fiscal_quarter"]) == ("AAPL", "10-K", 2024, None)


def test_ingest_job_not_found(client):
    assert client.get("/api/v1/ingest/jobs/missing").status_code == 404
    assert client.post("/api/v1/ingest/jobs/missing/retry").status_code == 404


def test_ingest_transcript_rejects_invalid_extension(client):
    resp = client.post(
        "/api/v1/ingest/transcript",
        data={"ticker": "AAPL", "year": "2024"},
        files={"file": ("transcript.docx", io.BytesIO(b"content"), "application/octet-stream")},
    )
    assert resp.status_code == 400


def test_ingest_transcript_valid_file(client, monkeypatch):
    from finsight.ingestion import pipeline

    monkeypatch.setattr(pipeline, "ingest_transcript_file", lambda **kwargs: "AAPL_TRANSCRIPT_2024_abc123")

    resp = client.post(
        "/api/v1/ingest/transcript",
        data={"ticker": "AAPL", "year": "2024", "quarter": "1"},
        files={"file": ("transcript.txt", io.BytesIO(b"Q1 earnings call transcript text."), "text/plain")},
    )
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "processing"
    assert body["job_id"]


def test_ingest_transcript_pipeline_failure_is_stored_in_job(temp_sqlite_db, monkeypatch):
    from finsight.ingestion import pipeline
    from finsight.ingestion import jobs
    from finsight.api.main import app

    def boom(**kwargs):
        raise ValueError("Parsed text is empty!")

    monkeypatch.setattr(pipeline, "ingest_transcript_file", boom)
    monkeypatch.setattr(jobs, "MAX_FAILURES", 1)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/ingest/transcript",
        data={"ticker": "AAPL", "year": "2024"},
        files={"file": ("transcript.txt", io.BytesIO(b""), "text/plain")},
    )
    assert resp.status_code == 202
    assert jobs.process_next_job()
    job_id = resp.json()["job_id"]
    job = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
    assert job["status"] == "failed"
    assert job["last_error"] == "Parsed text is empty!"


def test_query_endpoint_returns_engine_result(client, monkeypatch):
    from finsight.api import routes

    fake_result = {"answer": "Revenue grew 5%. [Source: AAPL 2024 10-K, p. 1]", "chunks": []}
    monkeypatch.setattr(routes, "query_rag_engine", lambda **kwargs: fake_result)

    resp = client.post("/api/v1/query", json={"query": "How did revenue grow?", "ticker": "AAPL"})
    assert resp.status_code == 200
    assert resp.json() == fake_result


def test_query_endpoint_engine_failure_returns_500(client, monkeypatch):
    from finsight.api import routes

    def boom(**kwargs):
        raise RuntimeError("ChromaDB unavailable")

    monkeypatch.setattr(routes, "query_rag_engine", boom)

    resp = client.post("/api/v1/query", json={"query": "anything"})
    assert resp.status_code == 500


def test_query_stream_endpoint_emits_sse_events(client, monkeypatch):
    from finsight.api import routes

    def fake_stream(**kwargs):
        yield {"type": "sources", "chunks": []}
        yield {"type": "token", "text": "Insufficient data in index."}
        yield {"type": "done"}

    monkeypatch.setattr(routes, "query_rag_engine_stream", fake_stream)

    resp = client.post("/api/v1/query/stream", json={"query": "anything"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert "event: sources" in resp.text
    assert "event: token" in resp.text
    assert "Insufficient data in index." in resp.text
    assert "event: done" in resp.text


@pytest.mark.parametrize("stream", [False, True])
def test_query_citations_open_the_exact_passage(client, tmp_path, monkeypatch, stream):
    import chromadb
    from finsight.query import engine, generator
    from finsight.vector_db import client as vector_db

    monkeypatch.setattr(vector_db, "_chroma_client", chromadb.PersistentClient(path=str(tmp_path / "chroma")))
    monkeypatch.setattr(generator, "MOCK_MODE", True)
    passages = {
        "q2_chunk_0": "Gross margin rose by 2 percentage points.",
        "q2_chunk_1": "Operating cash flow was $8 billion.",
    }
    indexed_chunks = [
        {
            "id": chunk_id, "text": text, "doc_id": "q2", "ticker": "AAPL",
            "form_type": "TRANSCRIPT", "year": 2024, "chunk_index": index, "page": 4,
        }
        for index, (chunk_id, text) in enumerate(passages.items())
    ]
    vector_db.upsert_chunks(indexed_chunks, [[1.0, 0.0], [0.0, 1.0]])
    retrieved = sorted(vector_db.get_all_chunks(), key=lambda chunk: chunk["id"])
    monkeypatch.setattr(engine, "search_filings", lambda **kwargs: retrieved)

    url = "/api/v1/query/stream" if stream else "/api/v1/query"
    response = client.post(url, json={"query": "What did management report?"})
    assert response.status_code == 200
    if stream:
        events = [event.splitlines() for event in response.text.strip().split("\n\n")]
        chunks = json.loads(events[0][1].removeprefix("data: "))["chunks"]
        answer = "".join(
            json.loads(data.removeprefix("data: "))["text"]
            for event, data in events if event == "event: token"
        )
    else:
        answer = response.json()["answer"]
        chunks = response.json()["chunks"]

    for number, (chunk, expected_text) in enumerate(zip(chunks, passages.values(), strict=True), start=1):
        assert f"{expected_text} [Source: {number}]" in answer
        passage = client.get(chunk["source_url"])
        assert passage.status_code == 200
        assert passage.headers["content-type"].startswith("text/plain")
        assert passage.text == f"AAPL 2024 TRANSCRIPT, p. 4\n\n{expected_text}"

    replacement = {**indexed_chunks[0], "page": 3}
    vector_db.replace_document_chunks("q2", [replacement], [[1.0, 0.0]])
    assert client.get(chunks[0]["source_url"]).status_code == 404
    assert client.get(chunks[1]["source_url"]).status_code == 404
    assert [chunk["id"] for chunk in vector_db.get_all_chunks()] == ["q2_chunk_0"]


def test_query_cites_legacy_passage_without_its_unverified_page(client, tmp_path, monkeypatch):
    import chromadb
    from finsight.query import engine, generator
    from finsight.vector_db import client as vector_db

    monkeypatch.setattr(vector_db, "_chroma_client", chromadb.PersistentClient(path=str(tmp_path / "chroma")))
    monkeypatch.setattr(generator, "MOCK_MODE", True)
    vector_db.get_collection().upsert(
        ids=["legacy_chunk_0"],
        documents=["The company updated its guidance."],
        embeddings=[[1.0, 0.0]],
        metadatas=[{
            "doc_id": "legacy", "ticker": "AAPL", "form_type": "TRANSCRIPT",
            "year": 2024, "chunk_index": 0, "page": 4,
        }],
    )
    monkeypatch.setattr(engine, "search_filings", lambda **kwargs: vector_db.get_all_chunks())

    result = client.post("/api/v1/query", json={"query": "What changed?"}).json()

    assert "[Source: 1]" in result["answer"]
    chunk = result["chunks"][0]
    assert chunk["metadata"]["page"] == 0
    passage = client.get(chunk["source_url"])
    assert passage.status_code == 200
    assert passage.text == "AAPL 2024 TRANSCRIPT\n\nThe company updated its guidance."
