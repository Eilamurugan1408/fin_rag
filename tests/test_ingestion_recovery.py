import os
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

import chromadb
import pytest
from fastapi.testclient import TestClient

from finsight.api.main import app
from finsight.database import connection, models
from finsight.ingestion import jobs, pipeline
from finsight.query import generator, search
from finsight.vector_db import client as vector_db


def _wait_for_job(client, job_id, status):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        response = client.get(f"/api/v1/ingest/jobs/{job_id}")
        assert response.status_code == 200
        job = response.json()
        if job["status"] == status:
            return job
        sleep(0.02)
    pytest.fail(f"Job {job_id} did not reach {status}: {job}")


@pytest.mark.parametrize("interrupt", [False, True], ids=["failed-attempt", "interrupted-attempt"])
def test_filing_import_resumes_after_restart_without_duplicate_records(temp_sqlite_db, tmp_path, monkeypatch, interrupt):
    accession = "0000320193-24-000001"
    source = tmp_path / "filing.txt"
    source.write_text("Operating cash flow was $8 billion.", encoding="utf-8")
    with closing(connection.get_db_connection()) as conn:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")

    filing = {
        "accession_number": accession, "filing_date": "2024-05-01", "report_date": "2024-03-31",
        "fiscal_year": 2024, "fiscal_quarter": 2, "url": "https://example.com/filing",
        "file_path": str(source),
    }
    monkeypatch.setattr(pipeline, "download_filings", lambda *args: iter([filing]))
    monkeypatch.setattr(pipeline, "get_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[1.0, 0.0]])
    monkeypatch.setattr(search, "MOCK_MODE", True)
    monkeypatch.setattr(generator, "MOCK_MODE", True)
    monkeypatch.setattr(vector_db, "_chroma_client", chromadb.PersistentClient(path=str(tmp_path / "chroma")))

    real_replace = pipeline.replace_document_chunks
    writes = 0

    def fail_after_indexing(*args):
        nonlocal writes
        real_replace(*args)
        writes += 1
        if writes == 1:
            if interrupt:
                raise SystemExit("worker interrupted after writing chunks")
            raise RuntimeError("worker failed after writing chunks")

    monkeypatch.setattr(pipeline, "replace_document_chunks", fail_after_indexing)
    request = {"ticker": "AAPL", "form_type": "10-Q", "fiscal_year": 2024}

    # Submit without a running worker, then simulate the first worker stopping mid-import.
    client = TestClient(app)
    response = client.post("/api/v1/ingest", json=request)
    assert response.status_code == 200
    job_id = response.json()["job_id"]
    assert client.get(f"/api/v1/ingest/jobs/{job_id}").json()["status"] == "queued"
    assert client.post("/api/v1/ingest", json=request).json()["job_id"] == job_id

    if interrupt:
        with pytest.raises(SystemExit):
            jobs.process_next_job()
        assert client.get(f"/api/v1/ingest/jobs/{job_id}").json()["status"] == "running"
    else:
        assert jobs.process_next_job()
        failed_attempt = client.get(f"/api/v1/ingest/jobs/{job_id}").json()
        assert failed_attempt["status"] == "queued"
        assert failed_attempt["attempts"] == 1
        assert failed_attempt["last_error"]
    assert len(vector_db.get_all_chunks()) == 1
    assert client.post("/api/v1/query", json={"query": "What was operating cash flow?"}).json()["chunks"] == []

    with TestClient(app) as restarted:
        completed = _wait_for_job(restarted, job_id, "succeeded")
        assert completed["attempts"] == 2
        assert completed["document_ids"] == [accession]
        docs = restarted.get("/api/v1/documents").json()["documents"]
        assert [(doc["id"], doc["status"]) for doc in docs] == [(accession, "PROCESSED")]
        assert [chunk["id"] for chunk in vector_db.get_all_chunks()] == [f"{accession}_chunk_0"]
        chunks = restarted.post("/api/v1/query", json={"query": "What was operating cash flow?"}).json()["chunks"]
        assert [chunk["id"] for chunk in chunks] == [f"{accession}_chunk_0"]


def test_transcript_bytes_survive_restart_and_same_name_uploads_stay_separate(temp_sqlite_db, tmp_path, monkeypatch):
    payload = b"Management discussed operating cash flow."
    next_payload = b"Management discussed operating margins."
    raw_dir = tmp_path / "raw"
    if os.name == "nt":
        raw_dir = Path("//?/" + raw_dir.as_posix())
    monkeypatch.setattr(pipeline, "RAW_CACHE_DIR", raw_dir)
    monkeypatch.setattr(pipeline, "get_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(vector_db, "_chroma_client", chromadb.PersistentClient(path=str(tmp_path / "chroma")))
    with closing(connection.get_db_connection()) as conn:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")

    fields = {"ticker": "AAPL", "year": "2024", "quarter": "2"}
    client = TestClient(app)
    response = client.post(
        "/api/v1/ingest/transcript", data=fields,
        files={"file": ("earnings.txt", payload, "text/plain")},
    )
    assert response.status_code == 202
    job_id = response.json()["job_id"]
    assert client.get(f"/api/v1/ingest/jobs/{job_id}").json()["status"] == "queued"

    with TestClient(app) as restarted:
        completed = _wait_for_job(restarted, job_id, "succeeded")
        response = restarted.post(
            "/api/v1/ingest/transcript", data=fields,
            files={"file": ("earnings.txt", next_payload, "text/plain")},
        )
        assert response.status_code == 202
        newer = _wait_for_job(restarted, response.json()["job_id"], "succeeded")
        docs = {doc["id"]: doc for doc in restarted.get("/api/v1/documents").json()["documents"]}
        indexed = {chunk["metadata"]["doc_id"]: chunk["text"] for chunk in vector_db.get_all_chunks()}

        for job, content in ((completed, payload), (newer, next_payload)):
            doc_id, = job["document_ids"]
            assert Path(docs[doc_id]["file_path"]).read_bytes() == content
            assert indexed[doc_id] == content.decode()
        assert len(docs) == len(indexed) == 2


def test_failed_job_can_be_retried_and_only_one_worker_runs(temp_sqlite_db, monkeypatch):
    monkeypatch.setattr(jobs, "MAX_FAILURES", 1)
    monkeypatch.setattr(pipeline, "ingest_ticker_filings", lambda *args: ["second-doc"])
    client = TestClient(app)
    request = {"ticker": "AAPL", "form_type": "10-K", "fiscal_year": 2024}
    first_id = client.post("/api/v1/ingest", json=request).json()["job_id"]

    def fail_with_another_worker_waiting(*args):
        assert not jobs.process_next_job()
        raise RuntimeError("Temporary SEC outage")

    monkeypatch.setattr(pipeline, "ingest_ticker_filings", fail_with_another_worker_waiting)
    second_id = client.post("/api/v1/ingest", json={**request, "fiscal_year": 2023}).json()["job_id"]
    assert jobs.process_next_job()
    assert client.get(f"/api/v1/ingest/jobs/{first_id}").json()["status"] == "failed"
    assert client.get(f"/api/v1/ingest/jobs/{second_id}").json()["attempts"] == 0

    assert client.post(f"/api/v1/ingest/jobs/{first_id}/retry").json()["job_id"] == first_id
    monkeypatch.setattr(pipeline, "ingest_ticker_filings", lambda *args: ["first-doc"])
    assert jobs.process_next_job()
    completed = client.get(f"/api/v1/ingest/jobs/{first_id}").json()
    assert (completed["status"], completed["attempts"], completed["document_ids"]) == ("succeeded", 2, ["first-doc"])
