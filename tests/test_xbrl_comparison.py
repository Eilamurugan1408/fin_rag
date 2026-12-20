import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from finsight.api.main import app
from finsight.ingestion import edgar_client


@pytest.fixture
def companies(monkeypatch, tmp_path, temp_sqlite_db):
    issuers = {"ALPHA": "0000001111", "BETA": "0000002222"}
    periods = {
        "ALPHA": {
            2024: {"quarter": 3, "start": "2024-01-01", "end": "2024-03-31", "revenue": 300, "income": 100},
            2023: {"quarter": 3, "start": "2023-01-01", "end": "2023-03-31", "revenue": 200, "income": 60},
        },
        "BETA": {
            2024: {"quarter": 2, "start": "2023-12-31", "end": "2024-03-30", "revenue": 600, "income": 100},
            2023: {"quarter": 2, "start": "2023-01-01", "end": "2023-04-01", "revenue": 400, "income": 70},
        },
    }

    def sec_request(url):
        ticker = next(ticker for ticker, cik in issuers.items() if f"CIK{cik}.json" in url)
        columns = ("accessionNumber", "form", "reportDate", "filingDate", "primaryDocument")
        rows, revenues, incomes = [], {}, {}
        for year, period in periods[ticker].items():
            accession = f"{issuers[ticker]}-{year % 100:02d}-000001"
            filed = f"{year}-06-01"
            rows.append((accession, "10-Q", period["end"], filed, "report.htm"))
            fact = {"accn": accession, "form": "10-Q", "fy": year, "fp": f"Q{period['quarter']}", "filed": filed}
            fact.update(start=period["start"], end=period["end"])
            unit = period.get("unit", "USD")
            if period.get("revenue") is not None:
                revenues.setdefault(unit, []).append({**fact, "val": period["revenue"]})
            if period.get("income") is not None:
                incomes.setdefault(unit, []).append({**fact, "val": period["income"]})
        if "companyfacts" in url:
            data = {"facts": {"us-gaap": {
                "Revenues": {"units": revenues},
                "OperatingIncomeLoss": {"units": incomes},
            }}}
        else:
            data = {"filings": {"recent": dict(zip(columns, zip(*rows), strict=True))}}
        return SimpleNamespace(json=lambda: data, content=json.dumps(data).encode())

    cache = Path("//?/" + tmp_path.as_posix()) if os.name == "nt" else tmp_path
    monkeypatch.setattr(edgar_client, "RAW_CACHE_DIR", cache)
    monkeypatch.setattr(edgar_client, "get_cik_for_ticker", issuers.__getitem__)
    monkeypatch.setattr(edgar_client, "_sec_request", sec_request)
    return periods


def compare(client, calculation="operating_margin", second_quarter=2):
    return client.post("/api/v1/financials/compare", json={
        "calculation": calculation,
        "companies": [
            {"ticker": "ALPHA", "fiscal_year": 2024, "fiscal_quarter": 3},
            {"ticker": "BETA", "fiscal_year": 2024, "fiscal_quarter": second_quarter},
        ],
    })


def test_aligns_different_fiscal_quarter_labels_by_dates_and_cites_each_side(companies):
    with TestClient(app) as client:
        response = compare(client)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "aligned"
    assert data["difference_percentage_points"] == "16.67"
    alpha, beta = [company["result"] for company in data["companies"]]
    assert (alpha["value"], beta["value"]) == ("33.33", "16.67")
    assert alpha["inputs"][0]["period"]["fiscal_quarter"] == 3
    assert beta["inputs"][0]["period"]["fiscal_quarter"] == 2
    for result, accession, values in (
        (alpha, "0000001111-24-000001", ["100", "300"]),
        (beta, "0000002222-24-000001", ["100", "600"]),
    ):
        facts = [source for item in result["inputs"] for source in item["facts"]]
        assert [fact["value"] for fact in facts] == values
        assert {fact["unit"] for fact in facts} == {"USD"}
        assert {fact["accession_number"] for fact in facts} == {accession}
        assert all(accession.replace("-", "") in fact["filing_url"] for fact in facts)


def test_preserves_available_company_when_other_company_lacks_a_fact(companies):
    companies["BETA"][2024]["income"] = None
    with TestClient(app) as client:
        data = compare(client).json()
    assert data["status"] == "unavailable"
    assert data["difference_percentage_points"] is None
    alpha, beta = data["companies"]
    assert alpha["result"]["inputs"][0]["facts"][0]["concept"] == "OperatingIncomeLoss"
    assert beta["result"] is None
    assert beta["error"]


def test_incompatible_currencies_keep_citations_and_withhold_difference(companies):
    companies["BETA"][2024]["unit"] = "EUR"
    with TestClient(app) as client:
        data = compare(client).json()
    assert data["status"] == "incompatible"
    assert data["difference_percentage_points"] is None
    assert any("currency" in issue.lower() for issue in data["issues"])
    assert [side["result"]["inputs"][0]["facts"][0]["unit"] for side in data["companies"]] == ["USD", "EUR"]


def test_growth_checks_prior_period_alignment_as_well_as_current_period(companies):
    companies["BETA"][2023].update(start="2022-10-02", end="2022-12-31")
    with TestClient(app) as client:
        data = compare(client, "revenue_growth").json()
    assert data["status"] == "incompatible"
    assert data["difference_percentage_points"] is None
    assert any("prior" in issue.lower() for issue in data["issues"])
    assert all(side["result"]["value"] == "50.00" for side in data["companies"])


def test_equal_fiscal_labels_do_not_override_different_reporting_dates(companies):
    companies["BETA"][2024].update(quarter=3, start="2024-02-01", end="2024-04-30")
    with TestClient(app) as client:
        response = compare(client, second_quarter=3)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "incompatible"
    assert data["difference_percentage_points"] is None
    assert any("start or end dates" in issue for issue in data["issues"])
    assert all(side["result"]["inputs"][0]["period"]["fiscal_quarter"] == 3 for side in data["companies"])
