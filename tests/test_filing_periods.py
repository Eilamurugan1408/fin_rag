import os
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import chromadb
from fastapi.testclient import TestClient

from finsight.api.main import app
from finsight.database import connection, models
from finsight.ingestion import edgar_client, jobs, pipeline
from finsight.query import generator, search
from finsight.vector_db import client as vector_db


def test_ingests_each_accession_and_filters_by_reported_fiscal_period(temp_sqlite_db, tmp_path, monkeypatch):
    q1 = "0000320193-24-000001"
    q2 = "0000320193-24-000002"
    q3 = "0000320193-24-000003"
    annual = "0000320193-25-000001"
    later = "0000320193-25-000002"

    def submissions(rows):
        keys = ("accessionNumber", "form", "reportDate", "filingDate", "primaryDocument")
        return dict(zip(keys, zip(*rows), strict=True))

    def filing(fiscal_year, period, passage):
        return (
            f'<ix:nonNumeric name="dei:DocumentFiscalYearFocus">{fiscal_year}</ix:nonNumeric>'
            f'<ix:nonNumeric name="dei:DocumentFiscalPeriodFocus">{period}</ix:nonNumeric>'
            f"<p>{passage}</p>"
        )

    archived = submissions([
        (q1, "10-Q", "2023-12-30", "2024-02-01", "q1.htm"),
        (q2, "10-Q", "2024-03-30", "2024-05-02", "q2.htm"),
    ])
    recent = submissions([
        (later, "10-Q", "2024-12-28", "2025-02-01", "later.htm"),
        (annual, "10-K", "2024-12-31", "2025-01-30", "annual.htm"),
        (q3, "10-Q", "2024-06-29", "2024-08-01", "q3.htm"),
        (q2, "10-Q", "2024-03-30", "2024-05-02", "q2.htm"),
    ])
    responses = {
        "CIK0000320193.json": {"filings": {"recent": recent, "files": [
            {"name": "CIK0000320193-submissions-001.json", "filingTo": "2024-05-02"},
        ]}},
        "CIK0000320193-submissions-001.json": archived,
        "q1.htm": "<p>First quarter operating cash flow was $1 billion.</p>",
        "FilingSummary.xml": '<FilingSummary><Report instance="q1.xml"/></FilingSummary>',
        "q1.xml": (
            '<xbrl xmlns:dei="http://xbrl.sec.gov/dei/2024">'
            "<dei:DocumentFiscalYearFocus>2024</dei:DocumentFiscalYearFocus>"
            "<dei:DocumentFiscalPeriodFocus>Q1</dei:DocumentFiscalPeriodFocus></xbrl>"
        ),
        "q2.htm": filing(2024, "Q2", "Second quarter operating cash flow was $2 billion."),
        "q3.htm": filing(2024, "Q3", "Third quarter operating cash flow was $3 billion."),
        "annual.htm": filing(2024, "FY", "Annual operating cash flow was $7 billion."),
        "later.htm": filing(2025, "Q1", "The next fiscal year's cash flow was $4 billion."),
    }
    requests = []

    def request(url):
        name = url.rsplit("/", 1)[-1]
        requests.append(name)
        value = responses[name]
        return SimpleNamespace(json=lambda: value, text=value)

    raw_dir = tmp_path / "raw"
    if os.name == "nt":
        raw_dir = Path("//?/" + raw_dir.as_posix())
    monkeypatch.setattr(edgar_client, "RAW_CACHE_DIR", raw_dir)
    monkeypatch.setattr(edgar_client, "get_cik_for_ticker", lambda _: "0000320193")
    monkeypatch.setattr(edgar_client, "_sec_request", request)
    monkeypatch.setattr(vector_db, "_chroma_client", chromadb.PersistentClient(path=str(tmp_path / "chroma")))
    monkeypatch.setattr(pipeline, "get_embeddings", lambda texts: [[1.0, 0.0] for _ in texts])
    monkeypatch.setattr(search, "get_embeddings", lambda texts: [[1.0, 0.0]])
    monkeypatch.setattr(search, "MOCK_MODE", True)
    monkeypatch.setattr(generator, "MOCK_MODE", True)
    with connection.get_db_connection() as conn:
        models.add_company(conn, "AAPL", "Apple Inc.", "0000320193")
    conn.close()

    with closing(TestClient(app)) as client:
        response = client.post("/api/v1/ingest", json={
            "ticker": "AAPL", "form_type": "10-Q", "fiscal_year": 2024, "fiscal_quarter": 2,
        })
        assert response.status_code == 200
        assert jobs.process_next_job()
        assert [doc["id"] for doc in client.get("/api/v1/documents").json()["documents"]] == [q2]

        for form_type in ("10-Q", "10-K", "10-Q"):
            response = client.post("/api/v1/ingest", json={
                "ticker": "AAPL", "form_type": form_type, "fiscal_year": 2024,
            })
            assert response.status_code == 200
            assert jobs.process_next_job()

        docs = client.get("/api/v1/documents", params={"fiscal_year": 2024}).json()["documents"]
        assert {d["id"]: d["fiscal_quarter"] for d in docs} == {q1: 1, q2: 2, q3: 3, annual: None}
        assert all(d["status"] == "PROCESSED" for d in docs)
        assert len({d["file_path"] for d in docs}) == 4
        annual_doc = next(d for d in docs if d["id"] == annual)
        assert (annual_doc["filing_date"], annual_doc["report_date"]) == ("2025-01-30", "2024-12-31")
        assert requests.count("q2.htm") == 1
        assert requests.count("q1.xml") == 1

        payload = {"query": "What was operating cash flow?", "ticker": "AAPL", "fiscal_year": 2024}
        all_quarters = client.post("/api/v1/query", json={**payload, "form_type": "10-Q"}).json()
        assert {c["metadata"]["accession_number"] for c in all_quarters["chunks"]} == {q1, q2, q3}

        second_quarter = client.post("/api/v1/query", json={**payload, "fiscal_quarter": 2}).json()
        assert {c["metadata"]["accession_number"] for c in second_quarter["chunks"]} == {q2}
        assert "$2 billion" in second_quarter["answer"]
        assert {c["metadata"]["doc_id"] for c in vector_db.get_all_chunks(fiscal_year=2024, fiscal_quarter=2)} == {q2}

        stream = client.post("/api/v1/query/stream", json={**payload, "fiscal_quarter": 1})
        assert q1 in stream.text
        assert q2 not in stream.text

        monkeypatch.setattr(search, "get_embeddings", lambda texts: [])
        keyword_only = client.post("/api/v1/query", json={**payload, "fiscal_quarter": 2}).json()
        match, = keyword_only["chunks"]
        assert match["metadata"]["accession_number"] == q2
        assert "$2 billion" in keyword_only["answer"]

        # Re-ingestion assigns verified fiscal metadata to a legacy record without duplicating it.
        with connection.get_db_connection() as conn:
            models.add_document(
                conn, "legacy-q1", "AAPL", "10-Q", "2025-02-01", later, "https://example.com", "legacy.htm",
                status="PROCESSED",
            )
        conn.close()
        response = client.post("/api/v1/ingest", json={
            "ticker": "AAPL", "form_type": "10-Q", "fiscal_year": 2025, "fiscal_quarter": 1,
        })
        assert response.status_code == 200
        assert jobs.process_next_job()
        docs = client.get("/api/v1/documents", params={"fiscal_year": 2025, "fiscal_quarter": 1}).json()["documents"]
        assert [(d["id"], d["accession_number"], d["status"]) for d in docs] == [("legacy-q1", later, "PROCESSED")]
