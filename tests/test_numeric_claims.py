import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from finsight.api.main import app
from finsight.query import engine, generator

VALID = {
    "source": 1,
    "evidence": "Operating cash flow was $2,000 million.",
    "values": ["$2 billion"],
    "period": "FY2024 Q2",
}
QUARTER = "FY2024 Q2\n\nOperating cash flow was $2,000 million. Gross margin was 30%."


def complete_with(monkeypatch, claims, *, partial=False):
    def create(**kwargs):
        choice = SimpleNamespace(
            finish_reason="stop",
            message=SimpleNamespace(content=json.dumps({"claims": claims, "partial": partial})),
        )
        return SimpleNamespace(choices=[choice])

    monkeypatch.setattr(generator, "MOCK_MODE", False)
    monkeypatch.setattr(generator, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(generator, "OpenAI", lambda **kwargs: SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
    ))


@pytest.fixture
def claims_client(temp_sqlite_db, monkeypatch, chunk_factory):
    chunk = chunk_factory("q2-chunk", QUARTER, form_type="10-Q")
    chunk["metadata"].update(fiscal_year=2024, fiscal_quarter=2, report_date="2023-12-31")
    monkeypatch.setattr(engine, "search_filings", lambda **kwargs: [chunk])
    with TestClient(app) as client:
        yield client


def test_json_and_stream_return_only_supported_parts(claims_client, monkeypatch):
    complete_with(monkeypatch, [
        VALID,
        {"source": 1, "evidence": "Gross margin was 30%.", "values": ["30 percentage points"], "period": "FY2024 Q2"},
    ])
    payload = {"query": "What were operating cash flow and the change in gross margin?", "fiscal_year": 2024, "fiscal_quarter": 2}
    response = claims_client.post("/api/v1/query", json=payload)
    assert response.status_code == 200
    answer = response.json()["answer"]
    assert "FY2024 Q2. Operating cash flow was $2,000 million. [Source: 1]" in answer
    assert "30" not in answer
    assert answer.endswith("Insufficient data for the remaining details.")

    response = claims_client.post("/api/v1/query/stream", json=payload)
    events = [event.splitlines() for event in response.text.strip().split("\n\n")]
    assert events[0][0] == "event: sources"
    assert events[-1][0] == "event: done"
    assert "".join(json.loads(data.removeprefix("data: "))["text"] for event, data in events if event == "event: token") == answer


@pytest.mark.parametrize("change", [
    {"values": ["$2 million"]},
    {"values": ["€2 billion"]},
    {"period": "FY2024 Q3"},
    {"evidence": "Net income was $2,000 million."},
    {"values": []},
    {"source": 2},
])
def test_abstains_when_numeric_claim_is_unsupported(claims_client, monkeypatch, change):
    complete_with(monkeypatch, [{**VALID, **change}])
    response = claims_client.post("/api/v1/query", json={"query": "What was the financial result?"})
    assert response.status_code == 200
    assert response.json()["chunks"]
    assert response.json()["answer"] == "Insufficient data in index."


def test_same_number_in_prior_period_is_not_verified(monkeypatch, chunk_factory):
    evidence = "Operating cash flow was $2,000 million in the previous quarter."
    chunk = chunk_factory("q2-chunk", f"FY2024 Q2\n\n{evidence}", form_type="10-Q")
    chunk["metadata"].update(fiscal_year=2024, fiscal_quarter=2, report_date="2023-12-31")
    complete_with(monkeypatch, [{**VALID, "evidence": evidence}])
    assert generator.generate_answer("What was current-quarter cash flow?", [chunk]) == "Insufficient data in index."


@pytest.mark.parametrize("description, supported", [
    ("For the three months ended December 31, 2023", True),
    ("For the six months ended December 31, 2023", False),
    ("For the three months ended September 30, 2023", False),
])
def test_uses_reporting_date_and_duration_to_verify_the_period(monkeypatch, chunk_factory, description, supported):
    evidence = f"{description}, operating cash flow was $2,000 million."
    chunk = chunk_factory("q2-chunk", evidence, form_type="10-Q")
    chunk["metadata"].update(fiscal_year=2024, fiscal_quarter=2, report_date="2023-12-31")
    complete_with(monkeypatch, [{**VALID, "evidence": evidence}], partial=True)
    answer = generator.generate_answer("What were cash flow and net income?", [chunk])
    if supported:
        assert f"FY2024 Q2. {evidence} [Source: 1]" in answer
        assert answer.endswith("Insufficient data for the remaining details.")
    else:
        assert answer == "Insufficient data in index."


def test_requires_every_quantity_in_a_supported_sentence(monkeypatch, chunk_factory):
    evidence = "Quarterly revenue was $33.7 billion, up 24% from a year earlier."
    chunk = chunk_factory("q2-call", f"FY2024 Q2\n\n{evidence}", form_type="TRANSCRIPT")
    chunk["metadata"].update(fiscal_year=2024, fiscal_quarter=2)
    claim = {**VALID, "evidence": evidence}
    complete_with(monkeypatch, [{**claim, "values": ["$33.7 billion"]}])
    assert generator.generate_answer("What was quarterly revenue?", [chunk]) == "Insufficient data in index."

    complete_with(monkeypatch, [{**claim, "values": ["$33.7 billion", "24 percent"]}])
    assert generator.generate_answer("What was quarterly revenue?", [chunk]) == f"- FY2024 Q2. {evidence} [Source: 1]"


def test_fiscal_metadata_alone_does_not_establish_a_claim_period(monkeypatch, chunk_factory):
    chunk = chunk_factory("untagged", VALID["evidence"], form_type="10-Q")
    chunk["metadata"].update(fiscal_year=2024, fiscal_quarter=2)
    complete_with(monkeypatch, [VALID])
    assert generator.generate_answer("How much cash flow was reported?", [chunk]) == "Insufficient data in index."
